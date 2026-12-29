-- Who may find a document: Workspace shared, or Restricted to this agent or department.
--
-- A source assigned to an agent or a department is restricted to the people of that
-- agent or department. Owners and admins may read every source. The assignment used
-- to be only a preference for ranking answers.
--
--   rag_sources.access   'workspace'   everyone in the workspace
--                        'restricted'  owners and admins, plus
--                          assigned to a department: members and managers of it;
--                          assigned to agents: people of any one of those agents, meaning
--                            people whose department the agent belongs to
--                            (agents.department) or is assigned to
--                            (department_resource_assignments), and the agent's creator;
--                          assigned to both: both must hold;
--                          assigned to nothing: owners and admins only.
--
-- A source is assigned to an agent in two places, and both count: rag_sources.agent_id,
-- and the agent's Knowledge panel (agent_knowledge_assignments, source_type
-- 'rag_source'). An assignment that is switched off keeps the source restricted and
-- lets nobody in.
--
-- The rule is in one place, restricted_rag_sources_for(). The backend asks it through
-- rag_reader().
--
-- What changes when applied, with the backend that comes with it:
--   * sources assigned in either place become 'restricted', the others 'workspace'; no
--     assignment is changed;
--   * a source is made restricted whenever it is assigned to an agent or a department.
--     Taking the assignment away, or deleting the agent or department, never shares it:
--     with nothing left to name its people it is for owners and admins until one of them
--     shares it or assigns it again, and with only a department left, for that
--     department. When what is deleted was one half of "agent and department", the other
--     half is taken off too, so it does not open the source up;
--   * an assignment in a Knowledge panel must name a source by its id. Spaces around the
--     id are taken off, and one that isn't an id is refused. Older ones with spaces or
--     capitals count for the source they name;
--   * a person's document search, in Chat and Voice too, finds Workspace shared documents
--     and the restricted ones that person may read;
--   * agent tasks, workflow steps and the document passages in /api/search use Workspace
--     shared documents only, whoever starts them. For /api/search that is until the backend
--     that comes with 20261230160000_document_access_direct_reads.sql, which answers for
--     the person asking.
--
-- Order: this migration first, then the backend; without it the new backend finds no
-- documents. Apply 20261230160000_document_access_direct_reads.sql in the same window. The
-- access rule can be relied on when both are applied and every backend instance runs the
-- new build.
--
-- See what will change first (read-only): scripts/document_access_preview.sql
--
-- Rollback: do not roll the backend back past this build, or undo this migration, without
-- a review by a workspace owner. To undo it: restore rag_search from
-- 20261013030000_retrieval_excludes_dead_sources.sql, then drop the triggers and functions
-- below and the access column.

-- -----------------------------------------------------------------------------
-- 1) The setting
-- -----------------------------------------------------------------------------
ALTER TABLE public.rag_sources ADD COLUMN IF NOT EXISTS access text NOT NULL DEFAULT 'workspace';

UPDATE public.rag_sources
   SET access = 'restricted'
 WHERE (agent_id IS NOT NULL OR department_id IS NOT NULL) AND access <> 'restricted';

-- The source_id of a Knowledge panel assignment is text. This is the id it names.
CREATE OR REPLACE FUNCTION public.panel_source_id(p_source_id text)
RETURNS text
LANGUAGE sql
IMMUTABLE
AS $$
  SELECT lower(btrim(p_source_id, E' \t\r\n'));
$$;

UPDATE public.rag_sources s
   SET access = 'restricted'
  FROM public.agent_knowledge_assignments k
 WHERE k.org_id = s.org_id AND k.source_type = 'rag_source' AND public.panel_source_id(k.source_id) = s.id::text
   AND s.access <> 'restricted';

ALTER TABLE public.rag_sources DROP CONSTRAINT IF EXISTS rag_sources_access_check;
ALTER TABLE public.rag_sources ADD CONSTRAINT rag_sources_access_check CHECK (access IN ('workspace', 'restricted'));

CREATE INDEX IF NOT EXISTS idx_rag_sources_restricted
  ON public.rag_sources (org_id) WHERE access = 'restricted';

CREATE INDEX IF NOT EXISTS idx_agent_knowledge_assignments_rag_source
  ON public.agent_knowledge_assignments (org_id, public.panel_source_id(source_id)) WHERE source_type = 'rag_source';

COMMENT ON COLUMN public.rag_sources.access IS
  'workspace: everyone in the workspace. restricted: only the people of the agents or department it is assigned to, and owners and admins.';

CREATE OR REPLACE FUNCTION public.rag_source_assigned_is_restricted()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
BEGIN
  IF NEW.agent_id IS NOT NULL OR NEW.department_id IS NOT NULL OR EXISTS (
    SELECT 1 FROM public.agent_knowledge_assignments k
     WHERE k.org_id = NEW.org_id AND k.source_type = 'rag_source' AND public.panel_source_id(k.source_id) = NEW.id::text
  ) THEN
    NEW.access := 'restricted';
  END IF;
  RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS rag_sources_assigned_is_restricted ON public.rag_sources;
CREATE TRIGGER rag_sources_assigned_is_restricted
  BEFORE INSERT OR UPDATE OF access, agent_id, department_id ON public.rag_sources
  FOR EACH ROW EXECUTE FUNCTION public.rag_source_assigned_is_restricted();

-- An assignment that names no source would restrict nothing without saying so.
CREATE OR REPLACE FUNCTION public.agent_knowledge_names_a_source()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
BEGIN
  IF NEW.source_type = 'rag_source' THEN
    NEW.source_id := public.panel_source_id(NEW.source_id)::uuid::text;
  END IF;
  RETURN NEW;
EXCEPTION WHEN invalid_text_representation THEN
  RAISE EXCEPTION 'A document source is assigned by its id.' USING ERRCODE = '22023';
END;
$$;

DROP TRIGGER IF EXISTS agent_knowledge_names_a_source ON public.agent_knowledge_assignments;
CREATE TRIGGER agent_knowledge_names_a_source
  BEFORE INSERT OR UPDATE OF source_type, source_id ON public.agent_knowledge_assignments
  FOR EACH ROW EXECUTE FUNCTION public.agent_knowledge_names_a_source();

-- Assigning a source in an agent's Knowledge panel. Taking it away changes nothing here:
-- the source stays restricted.
CREATE OR REPLACE FUNCTION public.agent_knowledge_restricts_source()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
BEGIN
  IF NEW.source_type = 'rag_source' THEN
    UPDATE public.rag_sources SET access = 'restricted'
     WHERE org_id = NEW.org_id AND id::text = NEW.source_id AND access <> 'restricted';
  END IF;
  RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS agent_knowledge_restricts_source ON public.agent_knowledge_assignments;
CREATE TRIGGER agent_knowledge_restricts_source
  AFTER INSERT OR UPDATE OF org_id, source_type, source_id ON public.agent_knowledge_assignments
  FOR EACH ROW EXECUTE FUNCTION public.agent_knowledge_restricts_source();

-- Runs before the foreign keys clear or delete what named the agent or department, as
-- the table owner: the person deleting an agent may not be able to write sources.
CREATE OR REPLACE FUNCTION public.rag_sources_of_deleted_owner()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
BEGIN
  IF TG_TABLE_NAME = 'agents' THEN
    -- With another agent left, the department and that agent still decide.
    UPDATE public.rag_sources s
       SET agent_id = CASE WHEN s.agent_id = OLD.id THEN NULL ELSE s.agent_id END,
           department_id = CASE WHEN s.agent_id <> OLD.id OR EXISTS (
             SELECT 1 FROM public.agent_knowledge_assignments k
              WHERE k.org_id = s.org_id AND k.source_type = 'rag_source'
                AND public.panel_source_id(k.source_id) = s.id::text AND k.agent_id <> OLD.id
           ) THEN s.department_id END
     WHERE s.org_id = OLD.org_id
       AND (s.agent_id = OLD.id OR EXISTS (
         SELECT 1 FROM public.agent_knowledge_assignments k
          WHERE k.org_id = s.org_id AND k.source_type = 'rag_source'
            AND public.panel_source_id(k.source_id) = s.id::text AND k.agent_id = OLD.id));
  ELSE
    DELETE FROM public.agent_knowledge_assignments k
     USING public.rag_sources s
     WHERE s.department_id = OLD.id AND k.org_id = s.org_id
       AND k.source_type = 'rag_source' AND public.panel_source_id(k.source_id) = s.id::text;
    UPDATE public.rag_sources SET agent_id = NULL, department_id = NULL WHERE department_id = OLD.id;
  END IF;
  RETURN OLD;
END;
$$;

DROP TRIGGER IF EXISTS agents_release_restricted_sources ON public.agents;
CREATE TRIGGER agents_release_restricted_sources
  BEFORE DELETE ON public.agents
  FOR EACH ROW EXECUTE FUNCTION public.rag_sources_of_deleted_owner();

DROP TRIGGER IF EXISTS departments_release_restricted_sources ON public.departments;
CREATE TRIGGER departments_release_restricted_sources
  BEFORE DELETE ON public.departments
  FOR EACH ROW EXECUTE FUNCTION public.rag_sources_of_deleted_owner();

-- -----------------------------------------------------------------------------
-- 2) The rule
-- -----------------------------------------------------------------------------
-- p_count_panels: false only for the owner's preview, to show what the Knowledge panels add
-- or take away.
CREATE OR REPLACE FUNCTION public.restricted_rag_sources_for(
  p_org_id uuid, p_user_id uuid, p_count_panels boolean DEFAULT true
)
RETURNS uuid[]
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
  WITH person AS (
    SELECT lower(m.role) IN ('owner', 'admin') AS is_admin
      FROM public.organization_members m
     WHERE m.org_id = p_org_id AND m.user_id = p_user_id
     LIMIT 1
  ), departments_of AS (
    SELECT d.id, lower(btrim(d.name)) AS name
      FROM public.department_members dm
      JOIN public.departments d ON d.id = dm.department_id
     WHERE dm.user_id = p_user_id AND d.org_id = p_org_id
  ), agents_of AS (
    SELECT a.id
      FROM public.agents a
     WHERE a.org_id = p_org_id
       AND (
         a.created_by = p_user_id
         OR EXISTS (
           SELECT 1 FROM departments_of o
            WHERE (o.name <> '' AND o.name = lower(btrim(a.department)))
               OR EXISTS (
                 SELECT 1 FROM public.department_resource_assignments x
                  WHERE x.org_id = p_org_id
                    AND x.department_id = o.id
                    AND x.resource_type = 'agent'
                    AND x.resource_id = a.id::text
               )
         )
       )
  ), assigned AS (
    SELECT public.panel_source_id(k.source_id) AS source_id, bool_or(k.enabled AND k.agent_id IN (SELECT id FROM agents_of)) AS lets_in
      FROM public.agent_knowledge_assignments k
     WHERE k.org_id = p_org_id AND k.source_type = 'rag_source' AND p_count_panels
     GROUP BY 1
  )
  SELECT coalesce(array_agg(s.id ORDER BY s.id), '{}')
    FROM public.rag_sources s
    CROSS JOIN person
    LEFT JOIN assigned k ON k.source_id = s.id::text
   WHERE s.org_id = p_org_id
     AND s.access = 'restricted'
     AND (
       person.is_admin
       OR (
         (s.department_id IS NOT NULL OR s.agent_id IS NOT NULL OR k.source_id IS NOT NULL)
         AND (s.department_id IS NULL OR s.department_id IN (SELECT id FROM departments_of))
         AND ((s.agent_id IS NULL AND k.source_id IS NULL)
              OR coalesce(s.agent_id IN (SELECT id FROM agents_of), false)
              OR coalesce(k.lets_in, false))
       )
     );
$$;

-- What the backend asks once per search. readable: the restricted sources this
-- person may use (none for no person). everything: an owner or admin, for whom
-- readable is every restricted source. version changes whenever any source of the
-- workspace becomes restricted or stops being restricted, so nothing cached before
-- the change is served after it.
CREATE OR REPLACE FUNCTION public.rag_reader(p_org_id uuid, p_user_id uuid DEFAULT NULL)
RETURNS jsonb
LANGUAGE sql
STABLE
SET search_path = public, pg_temp
AS $$
  SELECT CASE WHEN count(*) = 0
    THEN jsonb_build_object('readable', '[]'::jsonb, 'everything', false, 'version', 'none')
    ELSE jsonb_build_object(
      'readable', to_jsonb(public.restricted_rag_sources_for(p_org_id, p_user_id)),
      'everything', EXISTS (SELECT 1 FROM public.organization_members m
        WHERE m.org_id = p_org_id AND m.user_id = p_user_id AND lower(m.role) IN ('owner', 'admin')),
      'version', md5(string_agg(s.id::text, ',' ORDER BY s.id)))
    END
    FROM public.rag_sources s
   WHERE s.org_id = p_org_id AND s.access = 'restricted';
$$;

REVOKE ALL ON FUNCTION public.rag_source_assigned_is_restricted() FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.agent_knowledge_names_a_source() FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.agent_knowledge_restricts_source() FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.rag_sources_of_deleted_owner() FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.restricted_rag_sources_for(uuid, uuid, boolean) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.rag_reader(uuid, uuid) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.restricted_rag_sources_for(uuid, uuid, boolean) TO service_role;
GRANT EXECUTE ON FUNCTION public.rag_reader(uuid, uuid) TO service_role;

-- -----------------------------------------------------------------------------
-- 3) Vector search
-- -----------------------------------------------------------------------------
-- One version only: with the older ones left in place, a shorter call would be
-- ambiguous, or would skip the access rule.
DROP FUNCTION IF EXISTS public.rag_search(uuid, text, integer, uuid, uuid);
DROP FUNCTION IF EXISTS public.rag_search(uuid, text, integer, uuid, uuid, text);
DROP FUNCTION IF EXISTS public.rag_search(uuid, text, integer, uuid, uuid, text, uuid, uuid);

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
    AND e.environment = p_environment
    AND c.environment = p_environment
    AND d.environment = p_environment
    AND s.environment = p_environment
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
