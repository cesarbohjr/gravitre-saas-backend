BEGIN;
-- Aggregate usage is retained independently of individual operator deletion.
-- All increments (including the pre-existing CAS path) are accounted, never refunded.
CREATE TABLE IF NOT EXISTS public.organization_autonomous_usage_daily (
    org_id uuid NOT NULL REFERENCES public.organizations(id) ON DELETE CASCADE,
    usage_date date NOT NULL,
    action_count bigint NOT NULL DEFAULT 0 CHECK(action_count >= 0),
    token_count bigint NOT NULL DEFAULT 0 CHECK(token_count >= 0),
    spend_usd numeric NOT NULL DEFAULT 0 CHECK(spend_usd >= 0),
    PRIMARY KEY(org_id, usage_date)
);
ALTER TABLE public.organization_autonomous_usage_daily ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.organization_autonomous_usage_daily FROM PUBLIC, anon, authenticated;
GRANT SELECT ON public.organization_autonomous_usage_daily TO service_role;
REVOKE INSERT, UPDATE, DELETE ON public.operator_autonomous_usage_daily FROM anon, authenticated;
-- Migration and trigger installation occur transactionally; no writer may slip
-- between the backfill and trigger activation.
LOCK TABLE public.operator_autonomous_usage_daily IN SHARE ROW EXCLUSIVE MODE;
INSERT INTO public.organization_autonomous_usage_daily(org_id, usage_date, action_count, token_count, spend_usd)
SELECT org_id, usage_date, coalesce(sum(action_count),0), coalesce(sum(token_count),0), coalesce(sum(spend_usd),0)
FROM public.operator_autonomous_usage_daily GROUP BY org_id, usage_date
ON CONFLICT(org_id, usage_date) DO NOTHING;

CREATE OR REPLACE FUNCTION public.autonomous_limit(cfg jsonb, key text, integral boolean)
RETURNS numeric LANGUAGE plpgsql IMMUTABLE SET search_path=public,pg_temp AS $$
DECLARE n numeric;
BEGIN
    IF cfg IS NULL OR cfg='null'::jsonb THEN RETURN NULL; END IF;
    IF jsonb_typeof(cfg) <> 'object' THEN RAISE EXCEPTION 'invalid resource policy'; END IF;
    IF cfg->key IS NULL OR cfg->key='null'::jsonb THEN RETURN NULL; END IF;
    IF jsonb_typeof(cfg->key) <> 'number' THEN RAISE EXCEPTION 'invalid resource limit'; END IF;
    n := (cfg->>key)::numeric;
    IF n < 0 OR n::text IN ('NaN','Infinity','-Infinity') OR (integral AND (n<>trunc(n) OR n>2147483647)) THEN
        RAISE EXCEPTION 'invalid resource limit';
    END IF;
    RETURN n;
END; $$;

CREATE OR REPLACE FUNCTION public.track_organization_autonomous_usage()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=public,pg_temp AS $$
DECLARE a bigint; t bigint; s numeric; cfg jsonb; total public.organization_autonomous_usage_daily%ROWTYPE;
BEGIN
    a := NEW.action_count; t := NEW.token_count; s := NEW.spend_usd;
    IF TG_OP='UPDATE' THEN
        IF (NEW.org_id,NEW.operator_id,NEW.usage_date) IS DISTINCT FROM (OLD.org_id,OLD.operator_id,OLD.usage_date) THEN
            RAISE EXCEPTION 'immutable usage scope';
        END IF;
        a := NEW.action_count-OLD.action_count; t := NEW.token_count-OLD.token_count; s := NEW.spend_usd-OLD.spend_usd;
    END IF;
    IF a<0 OR t<0 OR s<0 THEN RAISE EXCEPTION 'usage cannot be refunded'; END IF;
    IF a=0 AND t=0 AND s=0 THEN RETURN NEW; END IF;
    SELECT settings->'enterprise'->'autonomousResourcePool' INTO cfg FROM public.organizations WHERE id=NEW.org_id FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION 'organization unavailable'; END IF;
    INSERT INTO public.organization_autonomous_usage_daily(org_id,usage_date) VALUES(NEW.org_id,NEW.usage_date)
      ON CONFLICT DO NOTHING;
    SELECT * INTO total FROM public.organization_autonomous_usage_daily WHERE org_id=NEW.org_id AND usage_date=NEW.usage_date FOR UPDATE;
    -- Only the service-only accounting RPC may record already incurred excess.
    -- Legacy CAS writers are still fenced by the pool when enabled.
    IF current_setting('gravitre.observed_usage',true) IS DISTINCT FROM 'yes' THEN
        IF total.action_count+a > public.autonomous_limit(cfg,'maxActionsPerDay',true)
          OR total.token_count+t > public.autonomous_limit(cfg,'maxTokensPerDay',true)
          OR total.spend_usd+s > public.autonomous_limit(cfg,'maxSpendUsdPerDay',false) THEN
            RAISE EXCEPTION 'enterprise autonomous resource pool exhausted';
        END IF;
    END IF;
    UPDATE public.organization_autonomous_usage_daily SET action_count=action_count+a, token_count=token_count+t, spend_usd=spend_usd+s
       WHERE org_id=NEW.org_id AND usage_date=NEW.usage_date;
    RETURN NEW;
END; $$;
DROP TRIGGER IF EXISTS track_organization_autonomous_usage ON public.operator_autonomous_usage_daily;
CREATE TRIGGER track_organization_autonomous_usage AFTER INSERT OR UPDATE ON public.operator_autonomous_usage_daily
FOR EACH ROW EXECUTE FUNCTION public.track_organization_autonomous_usage();

CREATE OR REPLACE FUNCTION public.record_enterprise_autonomous_usage(p_org uuid,p_operator uuid,p_day date,
    p_actions integer,p_tokens integer,p_spend numeric,p_enforce boolean)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=public,pg_temp AS $$
DECLARE cfg jsonb; defaults jsonb; op public.operators%ROWTYPE; u public.operator_autonomous_usage_daily%ROWTYPE;
    total public.organization_autonomous_usage_daily%ROWTYPE; cap numeric; used numeric; dimension text;
BEGIN
    IF p_org IS NULL OR p_operator IS NULL OR p_day IS NULL OR p_enforce IS NULL OR p_actions IS NULL OR p_tokens IS NULL OR p_spend IS NULL
       OR p_actions<0 OR p_tokens<0 OR p_spend<0 OR p_spend::text IN ('NaN','Infinity','-Infinity')
       OR p_spend<>round(p_spend,4) THEN RAISE EXCEPTION 'invalid usage increment'; END IF;
    SELECT settings->'enterprise'->'autonomousResourcePool', settings->'enterprise'->'autonomousRunBudgets'
        INTO cfg,defaults FROM public.organizations WHERE id=p_org FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION 'organization unavailable'; END IF;
    SELECT * INTO op FROM public.operators WHERE id=p_operator AND org_id=p_org FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION 'operator unavailable'; END IF;
    IF p_enforce AND (op.status IS DISTINCT FROM 'active' OR coalesce(op.execution_mode,'plan_only') NOT IN ('auto_with_approval','auto_trusted_scopes')
        OR to_jsonb(op)->>'deleted_at' IS NOT NULL) THEN RAISE EXCEPTION 'operator disabled'; END IF;
    INSERT INTO public.operator_autonomous_usage_daily(org_id,operator_id,usage_date) VALUES(p_org,p_operator,p_day)
        ON CONFLICT DO NOTHING;
    SELECT * INTO u FROM public.operator_autonomous_usage_daily WHERE org_id=p_org AND operator_id=p_operator AND usage_date=p_day FOR UPDATE;
    INSERT INTO public.organization_autonomous_usage_daily(org_id,usage_date) VALUES(p_org,p_day) ON CONFLICT DO NOTHING;
    SELECT * INTO total FROM public.organization_autonomous_usage_daily WHERE org_id=p_org AND usage_date=p_day FOR UPDATE;
    IF p_enforce THEN
        FOR dimension,cap,used IN SELECT * FROM (VALUES
            ('actions',coalesce(op.auto_run_max_actions_per_day,public.autonomous_limit(defaults,'maxActionsPerDay',true)),u.action_count::numeric),
            ('tokens',coalesce(op.auto_run_max_tokens_per_day,public.autonomous_limit(defaults,'maxTokensPerDay',true)),u.token_count::numeric),
            ('spend_usd',coalesce(op.auto_run_max_spend_usd_per_day,public.autonomous_limit(defaults,'maxSpendUsdPerDay',false)),u.spend_usd),
            ('actions',public.autonomous_limit(cfg,'maxActionsPerDay',true),total.action_count::numeric),
            ('tokens',public.autonomous_limit(cfg,'maxTokensPerDay',true),total.token_count::numeric),
            ('spend_usd',public.autonomous_limit(cfg,'maxSpendUsdPerDay',false),total.spend_usd)
        ) limits(d,c,u) LOOP
            IF used + (CASE dimension WHEN 'actions' THEN p_actions WHEN 'tokens' THEN p_tokens ELSE p_spend END) > cap THEN
                RETURN jsonb_build_object('status','blocked','dimension',dimension,'limit',cap,'used',used);
            END IF;
        END LOOP;
    ELSE
        PERFORM set_config('gravitre.observed_usage','yes',true);
    END IF;
    UPDATE public.operator_autonomous_usage_daily SET action_count=action_count+p_actions, token_count=token_count+p_tokens,
      spend_usd=spend_usd+p_spend,updated_at=now() WHERE org_id=p_org AND operator_id=p_operator AND usage_date=p_day;
    PERFORM set_config('gravitre.observed_usage','no',true);
    RETURN jsonb_build_object('status','reserved','org_id',p_org,'operator_id',p_operator,'usage_date',p_day);
END; $$;
REVOKE ALL ON FUNCTION public.autonomous_limit(jsonb,text,boolean) FROM PUBLIC,anon,authenticated;
REVOKE ALL ON FUNCTION public.track_organization_autonomous_usage() FROM PUBLIC,anon,authenticated;
REVOKE ALL ON FUNCTION public.record_enterprise_autonomous_usage(uuid,uuid,date,integer,integer,numeric,boolean) FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.record_enterprise_autonomous_usage(uuid,uuid,date,integer,integer,numeric,boolean) TO service_role;

COMMIT;
