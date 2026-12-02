-- Independently verified CRM observations are not writable by tenant API users.
CREATE TABLE IF NOT EXISTS public.nexus_crm_verified_readbacks (
  id uuid PRIMARY KEY REFERENCES public.crm_recommendation_outcomes(id) ON DELETE CASCADE,
  org_id uuid NOT NULL REFERENCES public.organizations(id) ON DELETE CASCADE,
  connector_type text NOT NULL CHECK (connector_type = 'hubspot'),
  external_record_id text NOT NULL CHECK (length(external_record_id) > 0),
  outcome_type text NOT NULL CHECK (outcome_type IN ('won', 'lost')),
  verification_method text NOT NULL CHECK (verification_method = 'hubspot_deal_readback'),
  observed_at timestamptz NOT NULL
);
ALTER TABLE public.nexus_crm_verified_readbacks ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.nexus_crm_verified_readbacks FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT ON public.nexus_crm_verified_readbacks TO service_role;
