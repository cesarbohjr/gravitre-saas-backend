-- Documents saved in the app belong to 'production'. The oldest ones say 'default', which means the same (as it does for connectors).
-- Chat asked for 'default' only, so it missed what had been saved since. Either name now finds both; 'staging' still finds only its own.
-- The rest of the function, and who may read what, is unchanged from 20261230150000.
--
-- Rollback: run section 3 of 20261230150000 again. No row is changed here.

CREATE OR REPLACE FUNCTION public.rag_search(
  p_org_id uuid,
  p_query_embedding text,
  p_top_k int,
  p_source_id uuid DEFAULT NULL,
  p_document_id uuid DEFAULT NULL,
  p_environment text DEFAULT 'default',
  p_department_id uuid DEFAULT NULL,
  p_agent_id uuid DEFAULT NULL,
  p_readable_source_ids uuid[] DEFAULT '{}'
)
RETURNS TABLE (
  chunk_id uuid,
  content text,
  source_id uuid,
  document_id uuid,
  chunk_index int,
  score float,
  source_title text,
  document_title text
)
LANGUAGE sql
STABLE
AS $$
  SELECT
    c.id AS chunk_id,
    c.content,
    c.source_id,
    c.document_id,
    c.chunk_index,
    (1 - (e.embedding <=> (p_query_embedding::vector(1536))))::float AS score,
    s.title AS source_title,
    d.title AS document_title
  FROM public.rag_embeddings e
  JOIN public.rag_chunks c ON c.id = e.chunk_id
  JOIN public.rag_documents d ON d.id = c.document_id
  JOIN public.rag_sources s ON s.id = c.source_id
  WHERE e.org_id = p_org_id
    AND s.org_id = p_org_id
    AND (s.access = 'workspace' OR s.id = ANY (coalesce(p_readable_source_ids, '{}')))
    AND d.is_active IS TRUE
    AND s.deleted_at IS NULL
    AND e.environment = ANY (CASE WHEN p_environment IN ('production', 'default') THEN ARRAY['production', 'default'] ELSE ARRAY[p_environment] END)
    AND c.environment = ANY (CASE WHEN p_environment IN ('production', 'default') THEN ARRAY['production', 'default'] ELSE ARRAY[p_environment] END)
    AND d.environment = ANY (CASE WHEN p_environment IN ('production', 'default') THEN ARRAY['production', 'default'] ELSE ARRAY[p_environment] END)
    AND s.environment = ANY (CASE WHEN p_environment IN ('production', 'default') THEN ARRAY['production', 'default'] ELSE ARRAY[p_environment] END)
    AND (p_source_id IS NULL OR c.source_id = p_source_id)
    AND (p_document_id IS NULL OR c.document_id = p_document_id)
    AND (
      p_department_id IS NULL
      OR s.department_id IS NULL
      OR s.department_id = p_department_id
    )
    AND (
      p_agent_id IS NULL
      OR s.agent_id IS NULL
      OR s.agent_id = p_agent_id
    )
  ORDER BY e.embedding <=> (p_query_embedding::vector(1536))
  LIMIT p_top_k;
$$;

REVOKE ALL ON FUNCTION public.rag_search(uuid, text, integer, uuid, uuid, text, uuid, uuid, uuid[]) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.rag_search(uuid, text, integer, uuid, uuid, text, uuid, uuid, uuid[]) TO service_role;
