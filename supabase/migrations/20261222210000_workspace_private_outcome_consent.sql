-- Separate workspace enrollment from unrelated writers replacing organizations.settings.
-- NULL means no choice. No backfill from adaptive learning or model-training preferences.
ALTER TABLE public.organizations ADD COLUMN private_outcome_consent jsonb;
