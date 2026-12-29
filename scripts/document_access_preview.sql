-- What document access will look like after the document access migrations (20261230150000, 20261230160000).
--
-- Read-only: run it before the migration to show a workspace's owners what will
-- change. One row per live source that is assigned to an agent or a department.
--
--   psql "$DATABASE_URL" -v org_id="'<workspace id>'" -f scripts/document_access_preview.sql
--
-- assigned_in: where the assignment was made. "agent Knowledge panel" rows come first:
--   those sources carry no agent or department themselves, so nothing on the source
--   shows today that they will become restricted.
-- can_find_today: everyone in the workspace, because an assignment only ordered answers.
-- can_find_after: owners and admins, plus the people of the department and of any one of
--   the agents.
-- To see what the agents' Knowledge panels do, compare people_without_panel with
-- people_after: who can find it by the source's own agent and department alone (everyone,
-- when it has neither), and who can with the panels counted. gain_through_panel and
-- lose_through_panel are the difference.
-- Not per person: agent tasks, workflow steps and the document passages in /api/search use
-- Workspace shared documents only, whoever starts them, so they stop finding every source
-- listed here. For /api/search that ends with the backend that comes with 20261230160000.
-- The rule is written out here because its functions do not exist before the
-- migration; tests/db/test_document_access_direct_pg.py checks both give the same people.
SET TRANSACTION READ ONLY;

WITH members AS (
  SELECT m.user_id, lower(m.role) AS role FROM public.organization_members m WHERE m.org_id = :org_id::uuid
), departments_of AS (
  SELECT dm.user_id, d.id, lower(btrim(d.name)) AS name
    FROM public.department_members dm JOIN public.departments d ON d.id = dm.department_id
   WHERE d.org_id = :org_id::uuid
), agents_of AS (
  SELECT m.user_id, a.id
    FROM members m JOIN public.agents a ON a.org_id = :org_id::uuid
   WHERE a.created_by = m.user_id OR EXISTS (
     SELECT 1 FROM departments_of o
      WHERE o.user_id = m.user_id
        AND ((o.name <> '' AND o.name = lower(btrim(a.department))) OR EXISTS (
          SELECT 1 FROM public.department_resource_assignments x
           WHERE x.org_id = :org_id::uuid AND x.department_id = o.id
             AND x.resource_type = 'agent' AND x.resource_id = a.id::text)))
), agents_named AS (
  SELECT s.id AS source_id, s.agent_id, true AS enabled, false AS in_panel
    FROM public.rag_sources s WHERE s.org_id = :org_id::uuid AND s.agent_id IS NOT NULL
  UNION ALL
  SELECT s.id, k.agent_id, k.enabled, true
    FROM public.agent_knowledge_assignments k
    JOIN public.rag_sources s ON s.org_id = k.org_id AND s.id::text = lower(btrim(k.source_id, E' \t\r\n'))
   WHERE k.org_id = :org_id::uuid AND k.source_type = 'rag_source'
), assigned AS (
  SELECT s.id, s.title, s.environment, s.department_id, d.name AS department,
         CASE WHEN NOT EXISTS (SELECT 1 FROM agents_named n WHERE n.source_id = s.id AND n.in_panel) THEN 'source'
              WHEN s.agent_id IS NULL AND s.department_id IS NULL THEN 'agent Knowledge panel'
              ELSE 'source and agent Knowledge panel' END AS assigned_in,
         ARRAY(SELECT DISTINCT a.name || CASE WHEN n.enabled THEN '' ELSE ' (switched off)' END
                 FROM agents_named n JOIN public.agents a ON a.id = n.agent_id WHERE n.source_id = s.id ORDER BY 1) AS agents
    FROM public.rag_sources s
    LEFT JOIN public.departments d ON d.id = s.department_id
   WHERE s.org_id = :org_id::uuid AND s.deleted_at IS NULL
     AND (s.department_id IS NOT NULL OR EXISTS (SELECT 1 FROM agents_named n WHERE n.source_id = s.id))
), can_find AS (
  SELECT s.id AS source_id, m.user_id,
         m.role IN ('owner', 'admin') OR (
           in_department AND (NOT EXISTS (SELECT 1 FROM agents_named n WHERE n.source_id = s.id) OR EXISTS (
             SELECT 1 FROM agents_named n JOIN agents_of o ON o.id = n.agent_id AND o.user_id = m.user_id
              WHERE n.source_id = s.id AND n.enabled))) AS after,
         m.role IN ('owner', 'admin') OR (
           in_department AND (NOT EXISTS (SELECT 1 FROM agents_named n WHERE n.source_id = s.id AND NOT n.in_panel) OR EXISTS (
             SELECT 1 FROM agents_named n JOIN agents_of o ON o.id = n.agent_id AND o.user_id = m.user_id
              WHERE n.source_id = s.id AND NOT n.in_panel))) AS without_panel
    FROM assigned s
    CROSS JOIN members m
    CROSS JOIN LATERAL (SELECT s.department_id IS NULL OR EXISTS (
      SELECT 1 FROM departments_of o WHERE o.user_id = m.user_id AND o.id = s.department_id) AS in_department) d
)
SELECT s.id AS source_id, s.title, s.environment, s.assigned_in, s.agents, s.department,
       (SELECT count(*) FROM public.rag_documents d WHERE d.source_id = s.id AND d.is_active) AS documents,
       (SELECT count(*) FROM members) AS can_find_today,
       count(*) FILTER (WHERE c.after) AS can_find_after,
       coalesce(array_agg(c.user_id ORDER BY c.user_id) FILTER (WHERE c.after AND NOT c.without_panel), '{}') AS gain_through_panel,
       coalesce(array_agg(c.user_id ORDER BY c.user_id) FILTER (WHERE c.without_panel AND NOT c.after), '{}') AS lose_through_panel,
       coalesce(array_agg(c.user_id ORDER BY c.user_id) FILTER (WHERE c.without_panel), '{}') AS people_without_panel,
       coalesce(array_agg(c.user_id ORDER BY c.user_id) FILTER (WHERE c.after), '{}') AS people_after
  FROM assigned s
  LEFT JOIN can_find c ON c.source_id = s.id
 GROUP BY s.id, s.title, s.environment, s.assigned_in, s.agents, s.department
 ORDER BY s.assigned_in <> 'agent Knowledge panel', s.title;
