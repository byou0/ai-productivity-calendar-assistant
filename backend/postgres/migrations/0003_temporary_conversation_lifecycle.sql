-- Existing conversations remain protected from automatic history deletion.
ALTER TABLE app.conversations
 ADD COLUMN last_user_activity_at timestamptz,
 ADD COLUMN retired_at timestamptz,
 ADD COLUMN history_deleted_at timestamptz,
 ADD COLUMN temporary_managed boolean NOT NULL DEFAULT false;
UPDATE app.conversations c SET last_user_activity_at=coalesce(
 (SELECT max(m.created_at) FROM app.chat_messages m WHERE m.owner_id=c.owner_id AND m.conversation_id=c.id AND m.role='user'),c.created_at);
CREATE INDEX conversations_cleanup ON app.conversations(last_user_activity_at,id)
 WHERE is_temporary AND temporary_managed AND history_deleted_at IS NULL;

-- Narrow maintenance capability: no caller-provided identity, dates or targets.
-- Fixed search_path; no dynamic SQL; never returns another user's identifiers.
-- The migration owner must be able to maintain FORCE-RLS tables.
CREATE FUNCTION app.cleanup_temporary_conversations() RETURNS integer
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog SET statement_timeout='10s' SET lock_timeout='5s' AS $$
DECLARE c record; affected integer:=0;
BEGIN
 FOR c IN SELECT candidate.owner_id,candidate.id FROM app.conversations candidate
  WHERE is_temporary AND temporary_managed AND history_deleted_at IS NULL
   AND (retired_at IS NOT NULL OR last_user_activity_at <= clock_timestamp()-interval '24 hours')
   AND NOT EXISTS(SELECT 1 FROM app.chat_turns t WHERE t.owner_id=candidate.owner_id AND t.conversation_id=candidate.id
    AND ((t.status='processing' AND t.lease_expires_at>=clock_timestamp()) OR EXISTS(
     SELECT 1 FROM app.agent_actions a WHERE a.owner_id=t.owner_id AND a.turn_id=t.id
      AND (a.status='executing' OR (a.undo_started_at IS NOT NULL AND a.undo_at IS NULL)))))
  ORDER BY last_user_activity_at,id LIMIT 25 FOR UPDATE SKIP LOCKED
 LOOP
  IF EXISTS(SELECT 1 FROM app.chat_turns t WHERE t.owner_id=c.owner_id AND t.conversation_id=c.id
   AND ((t.status='processing' AND t.lease_expires_at>=clock_timestamp()) OR EXISTS(
    SELECT 1 FROM app.agent_actions a WHERE a.owner_id=t.owner_id AND a.turn_id=t.id
     AND (a.status='executing' OR (a.undo_started_at IS NOT NULL AND a.undo_at IS NULL))))) THEN CONTINUE; END IF;
  UPDATE app.notification_rules n SET action_id=NULL WHERE n.owner_id=c.owner_id AND n.action_id IN
   (SELECT a.id FROM app.agent_actions a JOIN app.chat_turns t ON t.owner_id=a.owner_id AND t.id=a.turn_id
    WHERE t.owner_id=c.owner_id AND t.conversation_id=c.id);
  DELETE FROM app.agent_interactions WHERE owner_id=c.owner_id AND conversation_id=c.id;
  DELETE FROM app.chat_edits WHERE owner_id=c.owner_id AND conversation_id=c.id;
  DELETE FROM app.agent_undo_requests WHERE owner_id=c.owner_id AND conversation_id=c.id;
  DELETE FROM app.chat_turns WHERE owner_id=c.owner_id AND conversation_id=c.id;
  UPDATE app.conversations SET retired_at=coalesce(retired_at,clock_timestamp()),history_deleted_at=clock_timestamp(),
   title='Expired Quick Capture' WHERE owner_id=c.owner_id AND id=c.id;
  affected:=affected+1;
 END LOOP;
 RETURN affected;
END $$;
REVOKE ALL ON FUNCTION app.cleanup_temporary_conversations() FROM PUBLIC;
-- The context accessor belongs to request roles, not the execution-only worker.
REVOKE EXECUTE ON FUNCTION app.current_owner() FROM PUBLIC;
-- The API is never a global-maintenance executor. This entire migration runs
-- in one transaction: the newly created function is not visible to other
-- sessions until PUBLIC execution has been revoked and explicit grants commit.
DO $$ DECLARE role_name text; BEGIN
 -- Also remove any non-owner grants inherited from custom default ACLs.
 FOR role_name IN SELECT pg_get_userbyid(a.grantee) FROM pg_proc p,
  LATERAL aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a
  WHERE p.oid='app.cleanup_temporary_conversations()'::regprocedure
   AND a.grantee<>0 AND a.grantee<>p.proowner
 LOOP EXECUTE format('REVOKE ALL ON FUNCTION app.cleanup_temporary_conversations() FROM %I',role_name); END LOOP;
 FOREACH role_name IN ARRAY ARRAY['dehaze_api','anon','authenticated'] LOOP
  IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname=role_name) THEN
   IF role_name='dehaze_api' THEN GRANT EXECUTE ON FUNCTION app.current_owner() TO dehaze_api; END IF;
   EXECUTE format('REVOKE ALL ON FUNCTION app.cleanup_temporary_conversations() FROM %I',role_name);
  END IF;
 END LOOP;
 IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='dehaze_chat_maintenance') THEN
  IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='dehaze_chat_maintenance'
    AND (rolsuper OR rolbypassrls OR rolinherit OR rolcreatedb OR rolcreaterole OR rolreplication))
    OR EXISTS(SELECT 1 FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.member WHERE r.rolname='dehaze_chat_maintenance')
  THEN RAISE EXCEPTION 'Maintenance role has unsafe attributes or memberships'; END IF;
  GRANT USAGE ON SCHEMA app TO dehaze_chat_maintenance;
  GRANT EXECUTE ON FUNCTION app.cleanup_temporary_conversations() TO dehaze_chat_maintenance;
 END IF;
END $$;
