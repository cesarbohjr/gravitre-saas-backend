-- A restricted document source can name its readers, so that a page limited in Confluence can be read here by the people who may
-- view it there, besides owners and admins and the people of whatever it is assigned to. The sync fills this in.
--
-- Nothing changes for a source until a sync names readers. Order: after 20261230150000 and 20261230140000, and before the
-- backend that comes with it, whose Confluence sync needs the column.
--
-- Rollback: first stop Confluence syncs or go back to the earlier backend. Run restricted_rag_sources_for from
-- 20261230150000 again: the sources with readers are then for owners and admins. Then drop the column and
-- members_by_confirmed_email.

ALTER TABLE public.rag_sources ADD COLUMN IF NOT EXISTS readers uuid[] NOT NULL DEFAULT '{}';

COMMENT ON COLUMN public.rag_sources.readers IS
  'People who may read a restricted source besides owners, admins and the people it is assigned to. Set by a sync that follows the source app''s own permissions.';

-- As in 20261230150000, with the readers added. Still only for someone who is in the workspace now.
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
       OR p_user_id = ANY (s.readers)
       OR (
         (s.department_id IS NOT NULL OR s.agent_id IS NOT NULL OR k.source_id IS NOT NULL)
         AND (s.department_id IS NULL OR s.department_id IN (SELECT id FROM departments_of))
         AND ((s.agent_id IS NULL AND k.source_id IS NULL)
              OR coalesce(s.agent_id IN (SELECT id FROM agents_of), false)
              OR coalesce(k.lets_in, false))
       )
     );
$$;

-- Which of these emails are those of people in this workspace. Only a confirmed one counts: anyone can type any address.
CREATE OR REPLACE FUNCTION public.members_by_confirmed_email(p_org_id uuid, p_emails text[])
RETURNS TABLE (email text, user_id uuid)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
  SELECT lower(e.email), p.id
    FROM unnest(p_emails) AS e(email)
    CROSS JOIN LATERAL public.sign_in_for_email(e.email) p
    JOIN public.organization_members m ON m.org_id = p_org_id AND m.user_id = p.id
   WHERE p.confirmed;
$$;

REVOKE ALL ON FUNCTION public.members_by_confirmed_email(uuid, text[]) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.members_by_confirmed_email(uuid, text[]) TO service_role;
