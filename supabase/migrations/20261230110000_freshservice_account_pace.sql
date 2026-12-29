-- Freshservice counts requests for a whole account, not for each connection to it. Every connection pinned to one
-- account, in any workspace, now also draws on that account's one allowance: ten together, then 1.25 a second, so at most
-- 85 in any minute. Its lowest plan is reported to allow 100; that isn't confirmed in Freshservice's own documentation.
-- The signature is unchanged, so a backend from before this migration is paced the same way.
-- Undo: restore consume_connector_token from 20250220000002, then drop provider_account_rate_limits.
BEGIN;

CREATE TABLE public.provider_account_rate_limits (
  connector_type text NOT NULL,
  account text NOT NULL,
  tokens numeric NOT NULL CHECK (tokens >= 0),
  last_refill timestamptz NOT NULL,
  PRIMARY KEY (connector_type, account)
);

-- It spans workspaces, so no workspace may read or change it.
ALTER TABLE public.provider_account_rate_limits ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE public.provider_account_rate_limits FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.provider_account_rate_limits TO service_role;

CREATE OR REPLACE FUNCTION public.consume_connector_token(
  p_org_id uuid,
  p_step_type text,
  p_connector_type text,
  p_connector_id uuid,
  p_capacity numeric,
  p_refill_per_sec numeric
)
RETURNS boolean
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $function$
DECLARE
  c_account_capacity constant numeric := 10;
  c_account_refill constant numeric := 1.25;
  v_now timestamptz := now();
  v_tokens numeric;
  v_last timestamptz;
  v_account text;
  v_account_tokens numeric;
  v_account_last timestamptz;
  v_allowed boolean;
BEGIN
  INSERT INTO public.connector_rate_limits (
    org_id, step_type, connector_type, connector_id, capacity, refill_per_sec, tokens, last_refill, updated_at
  ) VALUES (
    p_org_id, p_step_type, p_connector_type, p_connector_id, p_capacity, p_refill_per_sec, p_capacity, v_now, v_now
  ) ON CONFLICT (org_id, step_type, connector_type, connector_id) DO NOTHING;

  SELECT tokens, last_refill INTO v_tokens, v_last
  FROM public.connector_rate_limits
  WHERE org_id = p_org_id AND step_type = p_step_type
    AND connector_type = p_connector_type AND connector_id = p_connector_id
  FOR UPDATE;
  v_tokens := LEAST(p_capacity, v_tokens + GREATEST(0, EXTRACT(EPOCH FROM (v_now - v_last))) * p_refill_per_sec);
  v_last := GREATEST(v_last, v_now);
  v_allowed := v_tokens >= 1;

  IF p_connector_type = 'freshservice' THEN
    SELECT NULLIF(config ->> 'freshservice_subdomain', '') INTO v_account
    FROM public.connectors WHERE id = p_connector_id AND org_id = p_org_id;
  END IF;
  -- Always the connection first and its account second, so two requests can't wait for each other.
  IF v_allowed AND v_account IS NOT NULL THEN
    INSERT INTO public.provider_account_rate_limits (connector_type, account, tokens, last_refill)
    VALUES (p_connector_type, v_account, c_account_capacity, v_now)
    ON CONFLICT (connector_type, account) DO NOTHING;
    SELECT tokens, last_refill INTO v_account_tokens, v_account_last
    FROM public.provider_account_rate_limits
    WHERE connector_type = p_connector_type AND account = v_account
    FOR UPDATE;
    v_account_tokens := LEAST(c_account_capacity,
      v_account_tokens + GREATEST(0, EXTRACT(EPOCH FROM (v_now - v_account_last))) * c_account_refill);
    v_allowed := v_account_tokens >= 1;
    UPDATE public.provider_account_rate_limits
    SET tokens = v_account_tokens - CASE WHEN v_allowed THEN 1 ELSE 0 END, last_refill = GREATEST(v_account_last, v_now)
    WHERE connector_type = p_connector_type AND account = v_account;
  END IF;

  UPDATE public.connector_rate_limits
  SET tokens = v_tokens - CASE WHEN v_allowed THEN 1 ELSE 0 END, last_refill = v_last,
      capacity = p_capacity, refill_per_sec = p_refill_per_sec, updated_at = v_now
  WHERE org_id = p_org_id AND step_type = p_step_type
    AND connector_type = p_connector_type AND connector_id = p_connector_id;
  RETURN v_allowed;
END;
$function$;

REVOKE ALL ON FUNCTION public.consume_connector_token(uuid, text, text, uuid, numeric, numeric) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.consume_connector_token(uuid, text, text, uuid, numeric, numeric) TO service_role;

COMMIT;
