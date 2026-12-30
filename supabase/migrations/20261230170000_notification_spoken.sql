-- When a notice was said aloud to its recipient, so no device says it again. Reading or dismissing it stays separate.
ALTER TABLE public.notifications ADD COLUMN IF NOT EXISTS spoken_at timestamptz;
COMMENT ON COLUMN public.notifications.spoken_at IS 'Set when Voice began saying this notice to its recipient; null while nobody has heard it.';
