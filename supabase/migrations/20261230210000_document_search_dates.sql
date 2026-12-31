-- Search only what changed since a date. The app accepted a date and ignored it.
--
-- document_changed_at: when a document last changed where it lives (Notion, Confluence, HubSpot and Zendesk pages keep that
-- date), or, for a document that has none, when this version of it was saved here. Read like a column; nothing is stored.
--
-- rag_search_since: rag_search, limited to documents changed since then. rag_search orders by the vector index, which offers a
-- fixed number of nearest passages and only then applies the other conditions, so a recent document behind many older ones
-- would be missed. Here the recent passages are chosen first and all of them compared, up to 5,000. Above that, comparing all
-- would be slow, and recent passages are common enough to be among the nearest: rag_search gives its 400 nearest and the older
-- ones are dropped. If too few are left, "complete" is false. Who may read what is the same rule as in rag_search
-- (20261230190000): change both together. A test compares them.
--
-- rag_search is untouched, so the backend that doesn't send a date works before and after. Without this migration a search with
-- a date says it couldn't finish; it isn't answered as if no date had been given.
--
-- Rollback: DROP FUNCTION public.rag_search_since(uuid, text, integer, timestamptz, uuid, uuid, text, uuid, uuid, uuid[]);
--           DROP FUNCTION public.document_changed_at(public.rag_documents);

CREATE OR REPLACE FUNCTION public.document_changed_at(doc public.rag_documents)
RETURNS timestamptz
LANGUAGE plpgsql
STABLE
SET search_path = ''
AS $$
DECLARE
  said text := coalesce(
    nullif(doc.metadata->>'notion_last_edited_time', ''),
    nullif(doc.metadata->>'confluence_version_created_at', ''),
    nullif(doc.metadata->>'hubspot_lastmodified', ''),
    nullif(doc.metadata->>'zendesk_updated_at', ''),
    nullif(doc.metadata->>'source_updated_at', '')
  );
BEGIN
  IF said ~ '^\d{12,13}$' THEN  -- HubSpot also answers in milliseconds.
    RETURN to_timestamp(said::numeric / 1000);
  ELSIF said ~ '^\d{4}-\d\d-\d\d' THEN
    RETURN said::timestamptz;
  END IF;
  RETURN doc.created_at;
EXCEPTION WHEN data_exception THEN  -- Not a date after all.
  RETURN doc.created_at;
END;
$$;

REVOKE ALL ON FUNCTION public.document_changed_at(public.rag_documents) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.document_changed_at(public.rag_documents) TO service_role;

CREATE OR REPLACE FUNCTION public.rag_search_since(
  p_org_id uuid,
  p_query_embedding text,
  p_top_k int,
  p_since timestamptz,
  p_source_id uuid DEFAULT NULL,
  p_document_id uuid DEFAULT NULL,
  p_environment text DEFAULT 'default',
  p_department_id uuid DEFAULT NULL,
  p_agent_id uuid DEFAULT NULL,
  p_readable_source_ids uuid[] DEFAULT '{}'
)
RETURNS jsonb  -- {"rows": as rag_search gives them, "complete": false when more may exist than were found}
LANGUAGE plpgsql
STABLE
SET plan_cache_mode = force_custom_plan  -- After five calls a shared plan would be used; with 40,000 passages that took 14 seconds, not 0.4.
AS $$
DECLARE
  most constant int := 5000;
  places text[] := CASE WHEN p_environment IN ('production', 'default') THEN ARRAY['production', 'default'] ELSE ARRAY[p_environment] END;
  passages uuid[];
  found jsonb;
BEGIN
  SELECT array_agg(id) INTO passages FROM (
    SELECT c.id
    FROM public.rag_documents d
    JOIN public.rag_chunks c ON c.document_id = d.id
    JOIN public.rag_sources s ON s.id = c.source_id
    WHERE d.org_id = p_org_id
      AND s.org_id = p_org_id
      AND (s.access = 'workspace' OR s.id = ANY (coalesce(p_readable_source_ids, '{}')))
      AND d.is_active IS TRUE
      AND s.deleted_at IS NULL
      AND c.environment = ANY (places)
      AND d.environment = ANY (places)
      AND s.environment = ANY (places)
      AND (p_source_id IS NULL OR c.source_id = p_source_id)
      AND (p_document_id IS NULL OR c.document_id = p_document_id)
      AND (p_department_id IS NULL OR s.department_id IS NULL OR s.department_id = p_department_id)
      AND (p_agent_id IS NULL OR s.agent_id IS NULL OR s.agent_id = p_agent_id)
      AND public.document_changed_at(d) >= p_since
    LIMIT most + 1
  ) recent;

  IF coalesce(cardinality(passages), 0) <= most THEN
    WITH compared AS MATERIALIZED (
      SELECT e.chunk_id AS id, e.embedding <=> (p_query_embedding::vector(1536)) AS distance
      FROM public.rag_embeddings e
      WHERE e.chunk_id = ANY (passages)
        AND e.org_id = p_org_id
        AND e.environment = ANY (places)
    ), nearest AS (
      SELECT * FROM compared WHERE distance IS NOT NULL ORDER BY distance LIMIT p_top_k
    )
    SELECT jsonb_agg(jsonb_build_object(
      'chunk_id', c.id, 'content', c.content, 'source_id', c.source_id, 'document_id', c.document_id, 'chunk_index', c.chunk_index,
      'score', 1 - n.distance, 'source_title', s.title, 'document_title', d.title) ORDER BY n.distance)
    INTO found
    FROM nearest n
    JOIN public.rag_chunks c ON c.id = n.id
    JOIN public.rag_documents d ON d.id = c.document_id
    JOIN public.rag_sources s ON s.id = c.source_id;
    RETURN jsonb_build_object('rows', coalesce(found, '[]'), 'complete', true);
  END IF;

  PERFORM set_config('hnsw.ef_search', '400', true);  -- How many of the nearest the index offers; 40 otherwise.
  SELECT jsonb_agg(to_jsonb(n) ORDER BY n.score DESC) INTO found
  FROM (
    SELECT r.*
    FROM public.rag_search(p_org_id, p_query_embedding, 400, p_source_id, p_document_id, p_environment, p_department_id, p_agent_id, p_readable_source_ids) r
    JOIN public.rag_documents d ON d.id = r.document_id
    WHERE public.document_changed_at(d) >= p_since
    ORDER BY r.score DESC
    LIMIT p_top_k
  ) n;
  RETURN jsonb_build_object('rows', coalesce(found, '[]'), 'complete', coalesce(jsonb_array_length(found), 0) >= p_top_k);
END;
$$;

REVOKE ALL ON FUNCTION public.rag_search_since(uuid, text, integer, timestamptz, uuid, uuid, text, uuid, uuid, uuid[]) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.rag_search_since(uuid, text, integer, timestamptz, uuid, uuid, text, uuid, uuid, uuid[]) TO service_role;

NOTIFY pgrst, 'reload schema';
