-- Durable Tier-0 invalidation for agent_memories. Additive; no production apply here.
-- Generations are opaque UUIDs to avoid reuse even after a row is recreated.
CREATE TABLE public.memory_cache_generations (
    org_id uuid PRIMARY KEY,
    generation uuid NOT NULL DEFAULT gen_random_uuid()
);
ALTER TABLE public.memory_cache_generations ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.memory_cache_generations FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT ON public.memory_cache_generations TO service_role;

CREATE FUNCTION public.bump_agent_memory_cache_generation()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public
AS $$
BEGIN
    -- Usage counters do not affect cached answer validity. All other changes
    -- conservatively invalidate, including changes in tenant ownership.
    IF TG_OP = 'UPDATE' THEN
        IF (to_jsonb(NEW) - 'usage_count' - 'last_used_at' - 'last_accessed_at')
           IS NOT DISTINCT FROM
           (to_jsonb(OLD) - 'usage_count' - 'last_used_at' - 'last_accessed_at') THEN
            RETURN NEW;
        END IF;
    END IF;
    IF TG_OP <> 'INSERT' THEN
        INSERT INTO public.memory_cache_generations(org_id) VALUES (OLD.org_id)
        ON CONFLICT (org_id) DO UPDATE SET generation = gen_random_uuid();
    END IF;
    IF TG_OP = 'INSERT' OR (TG_OP = 'UPDATE' AND NEW.org_id IS DISTINCT FROM OLD.org_id) THEN
        INSERT INTO public.memory_cache_generations(org_id) VALUES (NEW.org_id)
        ON CONFLICT (org_id) DO UPDATE SET generation = gen_random_uuid();
    END IF;
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION public.bump_agent_memory_cache_generation() FROM PUBLIC, anon, authenticated, service_role;
CREATE TRIGGER agent_memory_cache_generation
AFTER INSERT OR UPDATE OR DELETE ON public.agent_memories
FOR EACH ROW EXECUTE FUNCTION public.bump_agent_memory_cache_generation();

-- No memory contents are copied. An absent tenant row means no mutation since
-- installation; use a fixed schema-version token for that state. RPC absence
-- or denial must not be interpreted as an absent tenant row.
CREATE FUNCTION public.read_memory_cache_generation(p_org_id uuid)
RETURNS text LANGUAGE sql STABLE SECURITY INVOKER SET search_path = pg_catalog, public
AS $$
    SELECT CASE WHEN p_org_id IS NULL THEN NULL
      ELSE COALESCE((SELECT generation::text FROM public.memory_cache_generations
                     WHERE org_id = p_org_id), 'initial-v1') END;
$$;
REVOKE ALL ON FUNCTION public.read_memory_cache_generation(uuid) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.read_memory_cache_generation(uuid) TO service_role;
