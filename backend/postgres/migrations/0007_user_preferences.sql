-- Owner-scoped preferences; no credentials or action permissions.
CREATE TABLE app.user_preferences (
 owner_id uuid PRIMARY KEY DEFAULT app.current_owner() REFERENCES app.app_users(id) ON DELETE CASCADE,
 settings jsonb NOT NULL DEFAULT '{}',
 revision bigint NOT NULL DEFAULT 0 CHECK(revision>=0),
 CHECK(jsonb_typeof(settings)='object')
);
ALTER TABLE app.user_preferences ENABLE ROW LEVEL SECURITY;
ALTER TABLE app.user_preferences FORCE ROW LEVEL SECURITY;
CREATE POLICY owner_only ON app.user_preferences USING(owner_id=app.current_owner()) WITH CHECK(owner_id=app.current_owner());
REVOKE ALL ON app.user_preferences FROM PUBLIC;
DO $$ BEGIN
 IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='dehaze_api') THEN
  GRANT SELECT,INSERT,UPDATE ON app.user_preferences TO dehaze_api;
 END IF;
END $$;
