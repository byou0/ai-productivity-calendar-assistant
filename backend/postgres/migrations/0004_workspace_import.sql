-- Import provenance is owner-scoped; no existing data is imported or changed.
CREATE TABLE app.workspace_imports (
 id uuid PRIMARY KEY, owner_id uuid NOT NULL DEFAULT app.current_owner()
 REFERENCES app.app_users(id) ON DELETE CASCADE,
 source_sha256 text NOT NULL CHECK(source_sha256 ~ '^[0-9a-f]{64}$'),
 logical_sha256 text NOT NULL CHECK(logical_sha256 ~ '^[0-9a-f]{64}$'),
 mapping_version integer NOT NULL CHECK(mapping_version=1),
 manifest jsonb NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(owner_id), UNIQUE(owner_id,id), UNIQUE(owner_id,source_sha256));
CREATE TABLE app.workspace_import_mappings (
 owner_id uuid NOT NULL DEFAULT app.current_owner(), import_id uuid NOT NULL,
 entity text NOT NULL, source_id text NOT NULL, destination_id text NOT NULL,
 PRIMARY KEY(owner_id,import_id,entity,source_id),
 FOREIGN KEY(owner_id,import_id) REFERENCES app.workspace_imports(owner_id,id) ON DELETE CASCADE);
CREATE TABLE app.workspace_import_archive (
 owner_id uuid NOT NULL DEFAULT app.current_owner(), import_id uuid NOT NULL,
 entity text NOT NULL, source_id text NOT NULL, payload jsonb NOT NULL,
 PRIMARY KEY(owner_id,import_id,entity,source_id),
 FOREIGN KEY(owner_id,import_id) REFERENCES app.workspace_imports(owner_id,id) ON DELETE CASCADE);
ALTER TABLE app.conversations ADD COLUMN archived_import_id uuid;
ALTER TABLE app.conversations ADD FOREIGN KEY(owner_id,archived_import_id)
 REFERENCES app.workspace_imports(owner_id,id);
DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['workspace_imports','workspace_import_mappings','workspace_import_archive'] LOOP
  EXECUTE format('ALTER TABLE app.%I ENABLE ROW LEVEL SECURITY',t);
  EXECUTE format('ALTER TABLE app.%I FORCE ROW LEVEL SECURITY',t);
  EXECUTE format('CREATE POLICY owner_only ON app.%I USING (owner_id=app.current_owner()) WITH CHECK(owner_id=app.current_owner())',t);
  IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='dehaze_api') THEN
   EXECUTE format('GRANT SELECT,INSERT,UPDATE,DELETE ON app.%I TO dehaze_api',t);
  END IF;
 END LOOP;
END $$;
