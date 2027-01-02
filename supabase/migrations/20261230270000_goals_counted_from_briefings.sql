-- Which business briefing a goal came from, and how each record on that briefing's list has turned out since.
--
-- Members can edit a goal, so this can't live in it: whoever could change the link could change the result. Only the server reads or
-- writes this table. An owner or admin makes the link once, through the server; it is never changed afterwards, only removed with its goal.
-- A briefing that a goal is counted from can't be deleted on its own: the result would go with it. Deleting the workspace removes both.
--
-- Has to be there before the server that uses it. Safe to run again. Rollback: DROP TABLE public.briefing_goals.

CREATE TABLE IF NOT EXISTS public.briefing_goals (
  goal_id uuid PRIMARY KEY REFERENCES public.goals(id) ON DELETE CASCADE,
  org_id uuid NOT NULL REFERENCES public.organizations(id) ON DELETE CASCADE,
  sweep_id uuid NOT NULL REFERENCES public.intelligence_overview_sweeps(id),
  finding text NOT NULL,
  linked_by uuid,
  states jsonb,
  counted_at timestamptz,
  tried_at timestamptz,
  final boolean NOT NULL DEFAULT false,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS briefing_goals_to_count_idx ON public.briefing_goals (org_id, tried_at) WHERE NOT final;

ALTER TABLE public.briefing_goals ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.briefing_goals FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.briefing_goals TO service_role;
