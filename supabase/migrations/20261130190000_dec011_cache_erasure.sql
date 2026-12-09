-- Additive durable obligations for retired Tier-0 generations. No payload copied.
-- Obligations are deliberately retained for repeat sweeps, including snapshot restoration.
CREATE TABLE public.memory_cache_erasure_obligations (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    org_id uuid NOT NULL,
    retired_generation text NOT NULL CHECK (
        retired_generation = 'initial-v1' OR
        retired_generation ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (org_id, retired_generation)
);
ALTER TABLE public.memory_cache_erasure_obligations ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.memory_cache_erasure_obligations FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT ON public.memory_cache_erasure_obligations TO service_role;

CREATE FUNCTION public.retire_memory_cache_generation(p_org_id uuid)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE previous_token text;
BEGIN
    -- Serialize with every other generation mutation for this tenant.
    INSERT INTO public.memory_cache_generations(org_id) VALUES (p_org_id)
    ON CONFLICT (org_id) DO NOTHING;
    IF FOUND THEN
        previous_token := 'initial-v1';
    ELSE
        SELECT generation::text INTO STRICT previous_token
        FROM public.memory_cache_generations WHERE org_id = p_org_id FOR UPDATE;
        UPDATE public.memory_cache_generations SET generation = gen_random_uuid()
        WHERE org_id = p_org_id;
    END IF;
    INSERT INTO public.memory_cache_erasure_obligations(org_id, retired_generation)
    VALUES (p_org_id, previous_token) ON CONFLICT (org_id, retired_generation) DO NOTHING;
END;
$$;
REVOKE ALL ON FUNCTION public.retire_memory_cache_generation(uuid) FROM PUBLIC, anon, authenticated, service_role;

CREATE OR REPLACE FUNCTION public.bump_agent_memory_cache_generation()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
BEGIN
    IF TG_OP = 'UPDATE' THEN
        IF (to_jsonb(NEW) - 'usage_count' - 'last_used_at' - 'last_accessed_at')
           IS NOT DISTINCT FROM
           (to_jsonb(OLD) - 'usage_count' - 'last_used_at' - 'last_accessed_at') THEN
            RETURN NEW;
        END IF;
    END IF;
    -- Retire on every semantic mutation: a later delete must not leave older
    -- generations untracked. Neither cache I/O nor a second transaction is involved.
    IF TG_OP = 'UPDATE' AND NEW.org_id IS DISTINCT FROM OLD.org_id THEN
        -- Stable ordering for a transfer avoids opposite-direction row locks.
        PERFORM public.retire_memory_cache_generation(LEAST(OLD.org_id, NEW.org_id));
        PERFORM public.retire_memory_cache_generation(GREATEST(OLD.org_id, NEW.org_id));
    ELSIF TG_OP = 'INSERT' THEN
        PERFORM public.retire_memory_cache_generation(NEW.org_id);
    ELSE
        PERFORM public.retire_memory_cache_generation(OLD.org_id);
    END IF;
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION public.bump_agent_memory_cache_generation() FROM PUBLIC, anon, authenticated, service_role;

CREATE FUNCTION public.list_memory_cache_erasure_obligations(p_after bigint, p_limit integer)
RETURNS TABLE(id bigint, org_id uuid, retired_generation text)
LANGUAGE sql STABLE SECURITY INVOKER SET search_path = pg_catalog, public AS $$
    SELECT o.id, o.org_id, o.retired_generation
    FROM public.memory_cache_erasure_obligations o
    WHERE o.id > GREATEST(COALESCE(p_after, 0), 0)
    ORDER BY o.id LIMIT LEAST(GREATEST(COALESCE(p_limit, 100), 1), 100);
$$;
REVOKE ALL ON FUNCTION public.list_memory_cache_erasure_obligations(bigint, integer) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.list_memory_cache_erasure_obligations(bigint, integer) TO service_role;
