-- No privileges are granted to PUBLIC, Supabase anon, or authenticated roles.
-- Provision a dedicated server runtime role separately (see POSTGRES.md).
REVOKE ALL ON SCHEMA app FROM PUBLIC;
ALTER TABLE app.app_users ENABLE ROW LEVEL SECURITY;
ALTER TABLE app.app_users FORCE ROW LEVEL SECURITY;
CREATE POLICY own_user ON app.app_users USING (id=app.current_owner()) WITH CHECK(id=app.current_owner());
DO $$
DECLARE name text;
BEGIN
 FOREACH name IN ARRAY ARRAY['captures','items','reminders','routines','recurrence_rules','recurrence_marks',
  'conversations','chat_turns','chat_messages','chat_retry_requests','chat_tool_executions',
  'agent_actions','agent_interactions','chat_edits','agent_undo_requests','ai_turn_usage',
  'ai_request_usage','ai_tool_usage','calendar_accounts','calendar_oauth_states','calendar_operations',
  'screenshot_task_imports','notification_rules','notifications','notification_browser_receipts','notification_worker_leases']
 LOOP
  EXECUTE format('ALTER TABLE app.%I ENABLE ROW LEVEL SECURITY',name);
  EXECUTE format('ALTER TABLE app.%I FORCE ROW LEVEL SECURITY',name);
  EXECUTE format('CREATE POLICY owner_only ON app.%I USING (owner_id=app.current_owner()) WITH CHECK(owner_id=app.current_owner())',name);
  EXECUTE format('CREATE INDEX ON app.%I(owner_id)',name);
 END LOOP;
END $$;
