-- Additive inbox dismissal and an execution-only, bounded global dispatcher.
ALTER TABLE app.notifications ADD COLUMN dismissed_at timestamptz;
CREATE INDEX notification_rules_enabled ON app.notification_rules(owner_id) WHERE enabled;
CREATE FUNCTION app.claim_notification_work(worker uuid)
RETURNS TABLE(claimed_owner uuid) LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog SET statement_timeout='10s' SET lock_timeout='5s' AS $$
DECLARE candidate record;
BEGIN
 IF worker IS NULL THEN RAISE EXCEPTION 'Worker token is required'; END IF;
 FOR candidate IN
  SELECT u.id FROM app.app_users u
  LEFT JOIN app.notification_worker_leases l ON l.owner_id=u.id AND l.name='notifications'
  WHERE (l.expires_at IS NULL OR l.expires_at<clock_timestamp())
   AND (EXISTS(SELECT 1 FROM app.notification_rules r WHERE r.owner_id=u.id)
     OR EXISTS(SELECT 1 FROM app.reminders m WHERE m.owner_id=u.id AND m.status='pending' AND NOT m.legacy_unresolved))
  ORDER BY coalesce(l.expires_at,'epoch'::timestamptz),u.id LIMIT 10 FOR UPDATE OF u SKIP LOCKED
 LOOP
  INSERT INTO app.notification_worker_leases(owner_id,name,owner,expires_at)
   VALUES(candidate.id,'notifications',worker::text,clock_timestamp()+interval '5 minutes')
   ON CONFLICT(owner_id,name) DO UPDATE SET owner=excluded.owner,expires_at=excluded.expires_at
    WHERE app.notification_worker_leases.expires_at<clock_timestamp();
  IF FOUND THEN claimed_owner:=candidate.id; RETURN NEXT; END IF;
 END LOOP;
END $$;
-- The migration runner commits the function and revocations atomically.
REVOKE ALL ON FUNCTION app.claim_notification_work(uuid) FROM PUBLIC;
DO $$ DECLARE role_name text; BEGIN
 FOR role_name IN SELECT pg_get_userbyid(a.grantee) FROM pg_proc p,
  LATERAL aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a
  WHERE p.oid='app.claim_notification_work(uuid)'::regprocedure AND a.grantee<>0 AND a.grantee<>p.proowner
 LOOP EXECUTE format('REVOKE ALL ON FUNCTION app.claim_notification_work(uuid) FROM %I',role_name); END LOOP;
 FOREACH role_name IN ARRAY ARRAY['dehaze_api','anon','authenticated'] LOOP
  IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname=role_name) THEN
   EXECUTE format('REVOKE ALL ON FUNCTION app.claim_notification_work(uuid) FROM %I',role_name);
  END IF;
 END LOOP;
 IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='dehaze_notification_maintenance') THEN
  IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='dehaze_notification_maintenance'
   AND (rolsuper OR rolbypassrls OR rolinherit OR rolcreatedb OR rolcreaterole OR rolreplication))
   OR EXISTS(SELECT 1 FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.member WHERE r.rolname='dehaze_notification_maintenance')
  THEN RAISE EXCEPTION 'Notification maintenance role has unsafe attributes or memberships'; END IF;
  GRANT USAGE ON SCHEMA app TO dehaze_notification_maintenance;
  GRANT EXECUTE ON FUNCTION app.claim_notification_work(uuid) TO dehaze_notification_maintenance;
 END IF;
END $$;
