-- Transactional hint: PostgreSQL delivers NOTIFY only after commit.
-- The durable erasure ledger remains the only authority and periodic replay is mandatory.
CREATE FUNCTION public.notify_memory_cache_erasure_committed()
RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
BEGIN
    PERFORM pg_notify('memory_cache_erasure_committed', '');
    RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION public.notify_memory_cache_erasure_committed() FROM PUBLIC, anon, authenticated;
CREATE TRIGGER memory_cache_erasure_committed_hint
AFTER INSERT ON public.memory_cache_erasure_obligations
FOR EACH ROW EXECUTE FUNCTION public.notify_memory_cache_erasure_committed();
