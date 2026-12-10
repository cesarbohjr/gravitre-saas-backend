-- Origin is optional display metadata. Preserve historical and unspecified origins.
ALTER TABLE public.conversations
    DROP CONSTRAINT conversations_surface_check,
    ADD CONSTRAINT conversations_surface_check
        CHECK (surface IS NULL OR surface IN ('web', 'desktop', 'extension', 'voice', 'mobile'));
