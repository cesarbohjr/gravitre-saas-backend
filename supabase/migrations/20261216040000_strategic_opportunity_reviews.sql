-- Immutable human review of a server-computed strategic opportunity snapshot.
-- This is NOT an execution/approval queue and confers no workflow permissions.
CREATE TABLE public.strategic_opportunity_reviews (
    id uuid PRIMARY KEY,
    org_id uuid NOT NULL REFERENCES public.organizations(id) ON DELETE CASCADE,
    environment_id uuid NOT NULL REFERENCES public.environments(id) ON DELETE CASCADE,
    actor_id uuid NOT NULL,
    opportunity_id text NOT NULL CHECK (opportunity_id ~ '^strategy:[a-f0-9]{64}$'),
    decision text NOT NULL CHECK (decision IN ('prioritize_for_review', 'defer', 'dismiss')),
    snapshot jsonb NOT NULL CHECK (jsonb_typeof(snapshot) = 'object'),
    page_after uuid,
    page_limit integer NOT NULL CHECK (page_limit BETWEEN 1 AND 50),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (org_id, environment_id, opportunity_id)
);
CREATE INDEX strategic_opportunity_reviews_workspace_idx
    ON public.strategic_opportunity_reviews (org_id, environment_id, id);

ALTER TABLE public.strategic_opportunity_reviews ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.strategic_opportunity_reviews FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT, INSERT ON public.strategic_opportunity_reviews TO service_role;

CREATE FUNCTION public.guard_strategic_opportunity_review_workspace()
RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER SET search_path = '' AS $$
BEGIN
    PERFORM 1 FROM public.environments e WHERE e.id = NEW.environment_id
        AND e.org_id = NEW.org_id AND e.is_active IS TRUE FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'strategic review workspace is not active in organization' USING ERRCODE = '23514';
    END IF;
    IF NEW.snapshot->>'opportunityId' IS DISTINCT FROM NEW.opportunity_id
        OR NEW.snapshot->>'executionAuthorized' IS DISTINCT FROM 'false' THEN
        RAISE EXCEPTION 'strategic review snapshot is invalid' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION public.guard_strategic_opportunity_review_workspace() FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.guard_strategic_opportunity_review_workspace() TO service_role;
CREATE TRIGGER guard_strategic_opportunity_review_workspace BEFORE INSERT
ON public.strategic_opportunity_reviews FOR EACH ROW
EXECUTE FUNCTION public.guard_strategic_opportunity_review_workspace();
