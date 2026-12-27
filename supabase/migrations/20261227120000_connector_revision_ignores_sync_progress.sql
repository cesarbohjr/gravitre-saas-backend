-- A sync's saved progress no longer changes a connector's revision.
--
-- Why: a confirmed or approved Goal write pins connectors.updated_at, and every
-- check of that pin (confirm, execute, dispatch) refuses when it has moved. The
-- existing trigger moved it on every UPDATE, so a sync that only saved where it
-- had got to cancelled an approved action although nothing about the connection
-- had changed.
--
-- What: updated_at stays put only when an UPDATE changes nothing except
--   * the sync progress columns and config keys listed below, and
--   * status, when both the old and new values are usable ones (the backend's
--     ACTIVE_CONNECTOR_STATUSES; "active" -> "syncing" -> "healthy").
-- Everything else still moves it, including any column or config key not listed
-- here, any other status, a deletion, and a write that sets updated_at itself.
-- The pin checks are unchanged.
--
-- The key list must match SYNC_PROGRESS_KEYS in
-- backend/app/services/connector_sync_progress.py; a test compares them.
--
-- No table, column, constraint, policy, grant or stored row changes.
-- Rollback:
--   CREATE OR REPLACE TRIGGER connectors_set_updated_at BEFORE UPDATE ON public.connectors
--     FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();
--   DROP FUNCTION public.set_connector_revision();
-- NOT APPLIED to any managed database; apply only through the migration
-- governance runbook with owner approval.

CREATE OR REPLACE FUNCTION public.set_connector_revision()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = ''
AS $$
DECLARE
  progress_columns CONSTANT text[] := ARRAY['last_sync_at', 'last_sync_id', 'records_synced'];
  progress_keys CONSTANT text[] := ARRAY[
    'confluence_last_synced_at', 'confluence_rag_source_id', 'confluence_verify_position',
    'health',
    'hubspot_archived_cursors', 'hubspot_last_synced_at', 'hubspot_rag_source_id',
    'hubspot_sync_cursors', 'hubspot_verify_position',
    'notion_last_synced_at', 'notion_rag_source_id', 'notion_reconcile_position',
    'workday_last_synced_at', 'workday_rag_source_id',
    'zendesk_deleted_scan_since', 'zendesk_last_synced_at', 'zendesk_rag_source_id',
    'zendesk_sync_cursor', 'zendesk_verify_position'];
  usable CONSTANT text[] := ARRAY['active', 'connected', 'syncing', 'healthy'];
  before jsonb := pg_catalog.to_jsonb(OLD) OPERATOR(pg_catalog.-) progress_columns;
  after jsonb := pg_catalog.to_jsonb(NEW) OPERATOR(pg_catalog.-) progress_columns;
BEGIN
  IF OLD.status = ANY (usable) AND NEW.status = ANY (usable) THEN
    before := before OPERATOR(pg_catalog.-) 'status'::text;
    after := after OPERATOR(pg_catalog.-) 'status'::text;
  END IF;
  IF pg_catalog.jsonb_typeof(OLD.config) = 'object' AND pg_catalog.jsonb_typeof(NEW.config) = 'object' THEN
    before := pg_catalog.jsonb_set(before, '{config}', OLD.config OPERATOR(pg_catalog.-) progress_keys);
    after := pg_catalog.jsonb_set(after, '{config}', NEW.config OPERATOR(pg_catalog.-) progress_keys);
  END IF;
  IF before IS DISTINCT FROM after THEN
    NEW.updated_at := pg_catalog.now();
  END IF;
  RETURN NEW;
END;
$$;

CREATE OR REPLACE TRIGGER connectors_set_updated_at
  BEFORE UPDATE ON public.connectors
  FOR EACH ROW
  EXECUTE FUNCTION public.set_connector_revision();
