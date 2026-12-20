-- Atomic catalog asset publication (approved enrichment path).
--
-- Why: the approved enrichment writer inserted the new version snapshot with
-- published_at NULL, then moved marketplace_assets.current_version, then set
-- published_at. marketplace_asset_versions.published_at is NOT NULL DEFAULT now(),
-- and an explicit NULL does not fall back to the default, so every enrichment of
-- an existing catalog asset failed on the real schema. A pending row would also
-- be readable early: marketplace_asset_versions_select admits any signed-in user.
--
-- What: one function publishes the new snapshot and moves the catalog pointer in
-- a single transaction. Until it commits, other sessions still read the previous
-- version and cannot see the new snapshot. Any failure rolls back both.
--
-- Refusals (nothing is written):
--   * the asset is missing, tenant-owned, or owned by another publisher;
--   * the asset is archived;
--   * current_version is not the version the caller read (a newer version exists,
--     or a concurrent publish won). The caller rereads and retries; a retry of a
--     change that already committed finds it published and mints nothing.
-- Existing snapshots are never rewritten: the baseline insert keeps any row
-- already at that version, and the new version is always above every existing one.
--
-- No table, column, constraint, policy or grant on a table changes. SECURITY
-- INVOKER: the caller's own privileges apply. Only service_role may execute it.
-- NOT APPLIED to any managed database; apply only through the migration
-- governance runbook with owner approval.

CREATE OR REPLACE FUNCTION public.publish_catalog_asset_version(
  p_asset_id uuid,
  p_publisher_id uuid,
  p_expected_version integer,
  p_listing jsonb,
  p_change_summary text,
  p_baseline_summary text
) RETURNS integer
LANGUAGE plpgsql SECURITY INVOKER SET search_path=''
AS $$
DECLARE
  v_asset public.marketplace_assets%ROWTYPE;
  v_listing public.marketplace_assets%ROWTYPE;
  v_next integer;
BEGIN
  IF p_asset_id IS NULL OR p_publisher_id IS NULL OR p_expected_version IS NULL
     OR p_listing IS NULL OR jsonb_typeof(p_listing) <> 'object' THEN
    RAISE EXCEPTION 'catalog_publication_invalid' USING ERRCODE = '22023';
  END IF;

  SELECT * INTO v_asset FROM public.marketplace_assets WHERE id = p_asset_id FOR UPDATE;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'catalog_asset_not_found' USING ERRCODE = 'P0002';
  END IF;
  IF v_asset.org_id IS NOT NULL OR v_asset.publisher_id IS DISTINCT FROM p_publisher_id THEN
    RAISE EXCEPTION 'catalog_publisher_mismatch' USING ERRCODE = '42501';
  END IF;
  IF v_asset.status = 'archived' THEN
    RAISE EXCEPTION 'catalog_asset_archived' USING ERRCODE = '55000';
  END IF;
  IF v_asset.current_version <> p_expected_version THEN
    RAISE EXCEPTION 'catalog_version_stale' USING ERRCODE = '40001';
  END IF;

  -- Listing fields from the caller; identity and the pointer stay server-owned.
  v_listing := jsonb_populate_record(v_asset, p_listing);
  IF v_listing.published_at IS NULL THEN
    RAISE EXCEPTION 'catalog_publication_invalid' USING ERRCODE = '22023';
  END IF;

  -- Keep the version being replaced as a snapshot; an existing one is never rewritten.
  INSERT INTO public.marketplace_asset_versions (
    asset_id, version_number, config, required_connectors, required_permissions,
    install_variables, change_summary, published_at
  ) VALUES (
    v_asset.id, v_asset.current_version, v_asset.config, v_asset.required_connectors,
    v_asset.required_permissions, v_asset.install_variables, p_baseline_summary,
    coalesce(v_asset.published_at, v_listing.published_at)
  ) ON CONFLICT (asset_id, version_number) DO NOTHING;

  SELECT greatest(v_asset.current_version, coalesce(max(version_number), 0)) + 1 INTO v_next
  FROM public.marketplace_asset_versions WHERE asset_id = v_asset.id;

  INSERT INTO public.marketplace_asset_versions (
    asset_id, version_number, config, required_connectors, required_permissions,
    install_variables, change_summary, published_at
  ) VALUES (
    v_asset.id, v_next, v_listing.config, v_listing.required_connectors,
    v_listing.required_permissions, v_listing.install_variables, p_change_summary,
    v_listing.published_at
  );

  UPDATE public.marketplace_assets SET
    title = v_listing.title,
    description = v_listing.description,
    asset_type = v_listing.asset_type,
    category = v_listing.category,
    department = v_listing.department,
    tags = v_listing.tags,
    visibility = v_listing.visibility,
    status = v_listing.status,
    pricing_type = v_listing.pricing_type,
    price_cents = v_listing.price_cents,
    pack_tier = v_listing.pack_tier,
    currency = v_listing.currency,
    config = v_listing.config,
    required_connectors = v_listing.required_connectors,
    required_permissions = v_listing.required_permissions,
    install_variables = v_listing.install_variables,
    business_outcome = v_listing.business_outcome,
    use_case = v_listing.use_case,
    estimated_hours_saved = v_listing.estimated_hours_saved,
    published_at = v_listing.published_at,
    updated_at = v_listing.updated_at,
    current_version = v_next
  WHERE id = v_asset.id AND current_version = p_expected_version;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'catalog_version_stale' USING ERRCODE = '40001';
  END IF;

  RETURN v_next;
END;
$$;

REVOKE ALL ON FUNCTION public.publish_catalog_asset_version(uuid, uuid, integer, jsonb, text, text)
  FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.publish_catalog_asset_version(uuid, uuid, integer, jsonb, text, text)
  TO service_role;
