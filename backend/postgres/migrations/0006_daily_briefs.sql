-- One bounded cache slot per owner/timezone/Calendar preference. No action authority.
CREATE TABLE app.daily_briefs (
 owner_id uuid NOT NULL DEFAULT app.current_owner() REFERENCES app.app_users(id) ON DELETE CASCADE,
 timezone text NOT NULL CHECK(length(timezone)<=80),
 calendar boolean NOT NULL DEFAULT false,
 state jsonb NOT NULL DEFAULT '{}',
 PRIMARY KEY(owner_id,timezone,calendar)
);
ALTER TABLE app.daily_briefs ENABLE ROW LEVEL SECURITY;
ALTER TABLE app.daily_briefs FORCE ROW LEVEL SECURITY;
CREATE POLICY owner_only ON app.daily_briefs USING(owner_id=app.current_owner()) WITH CHECK(owner_id=app.current_owner());
REVOKE ALL ON app.daily_briefs FROM PUBLIC;
DO $$ BEGIN
 IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='dehaze_api') THEN
  GRANT SELECT,INSERT,UPDATE,DELETE ON app.daily_briefs TO dehaze_api;
 END IF;
END $$;
