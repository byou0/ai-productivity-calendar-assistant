"""Real PostgreSQL scheduling/HTTP tests; OpenAI is always mocked."""
from datetime import datetime,date,timezone,timedelta
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4
import json
from backend.postgres import scheduling,items
from backend.postgres.database import owned_transaction
from backend.postgres.chat import Chat
from backend.recurrence_schemas import Schedule

STAMP=datetime(2026,12,4,17,tzinfo=timezone.utc)


def schedule(frequency='weekly',start='2026-12-05',**extra):
    return {'frequency':frequency,'start_date':start,'weekdays':[],'scheduled_time':'10:00','timezone':'America/New_York',**extra}


class SchedulingChecks:
    def routine(self,rule=None):
        response=self.client.post('/routines',headers=self.headers_a,json={'title':'Weekly study session','schedule':rule})
        self.assertEqual(response.status_code,201,response.text)
        return response.json()
    def task(self,rule):
        response=self.client.post('/items',headers=self.headers_a,json={'title':'Recurring task','type':'task','section':'on_horizon','section_mode':'automatic','recurrence_schedule':rule})
        self.assertEqual(response.status_code,201,response.text)
        return response.json()
    def ai(self,cid,name,args):
        def reply(history,zone,stamp,execute):
            result=json.loads(execute(SimpleNamespace(name=name,arguments=json.dumps(args),call_id=str(uuid4()))))
            self.assertTrue(result.get('ok'),result)
            execute.finalize();return ''
        with patch('backend.postgres.chat.provider.generate_reply',side_effect=reply): result,_=self.message(cid,'Synthetic scheduling request')
        self.assertEqual(result.status_code,200,result.text)
        self.assertEqual(result.json()['status'],'succeeded',result.text)
        return result.json()
    def action(self,response):
        rows=[block for block in response['assistant_message']['envelope']['blocks'] if block['type']=='action_result']
        self.assertTrue(rows,response)
        self.assertEqual(rows[-1]['status'],'succeeded',rows[-1])
        return rows[-1]
    def undo(self,cid,aid,headers=None):
        return self.client.post(f'/chat/conversations/{cid}/actions/{aid}/undo',headers=headers or self.headers_a,json={'request_id':str(uuid4())})

    def test_scheduling_saturday_and_all_cadences(self):
        with patch('backend.recurrence.now',return_value=STAMP):
            for rule,day in [(schedule(),'2026-12-05'),(schedule('daily'),'2026-12-05'),(schedule('weekdays',weekdays=[0,2,4]),'2026-12-07'),(schedule('monthly',day_of_month=31),'2026-12-31')]:
                with self.subTest(rule=rule):
                    row=self.routine(rule)
                    self.assertEqual(row['next_occurrence']['occurrence_date'],day)
                    self.assertEqual(Schedule.model_validate(row['schedule']),Schedule.model_validate(rule))
                    self.assertEqual(self.client.get(f"/routines/{row['id']}",headers=self.headers_b).status_code,404)
            invalid=self.client.post('/routines',headers=self.headers_a,json={'title':'Invalid','schedule':schedule(weekdays=[5])})
            self.assertEqual(invalid.status_code,422)

    def test_scheduling_early_complete_cleared_and_concurrent_receipts(self):
        with patch('backend.recurrence.now',return_value=STAMP):
            task=self.task(schedule())
            target=task['recurrence']['completion_target']
            self.assertEqual(datetime.fromisoformat(task['due_at']),datetime(2026,12,5,15,tzinfo=timezone.utc))
            body={'request_id':str(uuid4()),'expected_revision':task['revision'],'rule_id':target['rule_id'],'occurrence_date':target['occurrence_date']}
            url=f"/items/{task['id']}/recurrence/occurrences"
            with ThreadPoolExecutor(max_workers=2) as workers:
                results=list(workers.map(lambda _:self.client.post(url,headers=self.headers_a,json=body),range(2)))
            self.assertTrue(all(result.status_code==200 for result in results),[result.text for result in results])
            self.assertEqual(results[0].json()['id'],results[1].json()['id'])
            current=self.client.get(f"/items/{task['id']}",headers=self.headers_a).json()
            self.assertIsNone(current['completed_at'])
            self.assertEqual(current['recurrence']['completion_target']['occurrence_date'],'2026-12-12')
            cleared=self.client.get('/items/cleared',headers=self.headers_a)
            self.assertEqual(cleared.status_code,200,cleared.text)
            self.assertEqual(cleared.json()['records'][0]['completed_count'],1)
            history=self.client.get(f"/items/{task['id']}/recurrence/completions",headers=self.headers_a).json()
            self.assertEqual(len(history['records']),1)
            self.assertEqual(history['records'][0]['occurrence_date'],'2026-12-05')

    def test_scheduling_monthly_early_completion_and_short_months(self):
        with patch('backend.recurrence.now',return_value=datetime(2028,2,1,tzinfo=timezone.utc)):
            task=self.task(schedule('monthly','2028-02-01',day_of_month=31,scheduled_time=None))
            self.assertEqual(task['due_date'],'2028-02-29')
            response=self.client.patch(f"/items/{task['id']}",headers=self.headers_a,json={'expected_revision':task['revision'],'completed':True})
            self.assertEqual(response.status_code,200,response.text)
            self.assertEqual(response.json()['due_date'],'2028-03-31')
            self.assertIsNone(response.json()['completed_at'])
            conflict=self.client.patch(f"/items/{task['id']}",headers=self.headers_a,json={'due_date':'2028-03-10'})
            self.assertEqual(conflict.status_code,409)

    def test_scheduling_passive_pause_resume_history_and_isolation(self):
        with patch('backend.recurrence.now',return_value=STAMP):
            row=self.routine()
            mark=self.client.post(f"/routines/{row['id']}/occurrences",headers=self.headers_a,json={'request_id':str(uuid4()),'expected_revision':row['revision']})
            self.assertEqual(mark.status_code,200,mark.text)
            current=self.client.get(f"/routines/{row['id']}",headers=self.headers_a).json()
            self.assertEqual(current['elapsed_seconds'],0)
            paused=self.client.patch(f"/routines/{row['id']}",headers=self.headers_a,json={'expected_revision':current['revision'],'paused':True}).json()
            blocked=self.client.post(f"/routines/{row['id']}/occurrences",headers=self.headers_a,json={'request_id':str(uuid4()),'expected_revision':paused['revision']})
            self.assertEqual(blocked.status_code,409)
            resumed=self.client.patch(f"/routines/{row['id']}",headers=self.headers_a,json={'expected_revision':paused['revision'],'paused':False})
            self.assertEqual(resumed.status_code,200)
            history=self.client.get(f"/routines/{row['id']}/history?start=2026-12-01&end=2026-12-31",headers=self.headers_a)
            self.assertEqual(len(history.json()),1)
            self.assertEqual(self.client.patch(f"/routines/{row['id']}",headers=self.headers_b,json={'expected_revision':row['revision'],'title':'Other'}).status_code,404)

    def test_scheduling_reminder_crud_and_cross_owner_parent(self):
        task=self.task(schedule())
        data={'remind_date':'2026-12-05','timezone':'America/New_York','remind_text':'Saturday'}
        foreign=self.client.post(f"/items/{task['id']}/reminders",headers=self.headers_b,json=data)
        self.assertEqual(foreign.status_code,404)
        response=self.client.post(f"/items/{task['id']}/reminders",headers=self.headers_a,json=data)
        self.assertEqual(response.status_code,201,response.text)
        row=response.json()
        updated=self.client.patch(f"/reminders/{row['id']}",headers=self.headers_a,json={'expected_revision':row['revision'],'status':'dismissed'})
        self.assertEqual(updated.status_code,200,updated.text)
        self.assertEqual(updated.json()['status'],'dismissed')
        stale=self.client.patch(f"/reminders/{row['id']}",headers=self.headers_a,json={'expected_revision':row['revision'],'status':'pending'})
        self.assertEqual(stale.status_code,409)
        self.assertEqual(self.client.get(f"/reminders/{row['id']}",headers=self.headers_b).status_code,404)

    def test_scheduling_ai_routine_confirmation_completion_and_undo(self):
        with patch('backend.recurrence.now',return_value=STAMP):
            cid=self.conversation(temporary=True)
            proposed=self.ai(cid,'create_routine',{'action_key':'study','scope':'high_impact','assumptions':[],'routine':{'title':'Weekly study session','schedule':schedule()}})
            question=next(block for block in proposed['assistant_message']['envelope']['blocks'] if block['type']=='interaction')
            foreign,_=self.confirm(self.conversation(headers=self.headers_b),question,headers=self.headers_b)
            self.assertEqual(foreign.status_code,404)
            confirmed,_=self.confirm(cid,question);action=self.action(confirmed.json())
            routine=self.client.get(f"/routines/{action['resource_id']}",headers=self.headers_a).json()
            self.assertEqual(routine['schedule']['start_date'],'2026-12-05')
            self.assertEqual(self.undo(cid,action['action_id'],self.headers_b).status_code,404)
            self.assertEqual(self.undo(cid,action['action_id']).status_code,200)
            self.assertEqual(self.client.get(f"/routines/{routine['id']}",headers=self.headers_a).status_code,404)

    def test_scheduling_ai_mark_undo_and_newer_state_protection(self):
        with patch('backend.recurrence.now',return_value=STAMP):
            task=self.task(schedule())
            target=task['recurrence']['completion_target'];cid=self.conversation()
            args={'action_key':'done','scope':'specific','assumptions':[],'item_id':task['id'],'expected_revision':task['revision'],'rule_id':target['rule_id'],'occurrence_date':target['occurrence_date'],'status':'completed'}
            action=self.action(self.ai(cid,'mark_task_occurrence',args))
            self.assertEqual(self.client.get('/items/cleared',headers=self.headers_a).json()['records'][0]['completed_count'],1)
            undone=self.undo(cid,action['action_id']);self.assertEqual(undone.status_code,200,undone.text)
            self.assertEqual(self.client.get('/items/cleared',headers=self.headers_a).json()['records'],[])
            current=self.client.get(f"/items/{task['id']}",headers=self.headers_a).json()
            self.assertEqual(current['recurrence']['completion_target']['occurrence_date'],target['occurrence_date'])
            self.assertEqual(self.undo(cid,action['action_id']).status_code,200)

    def test_scheduling_ai_attached_reminder_and_undo(self):
        task=self.task(schedule());cid=self.conversation()
        args={'action_key':'remind','scope':'specific','assumptions':[],'item_id':task['id'],'item_action_key':None,'reminder':{'remind_date':'2026-12-05','timezone':'UTC'}}
        action=self.action(self.ai(cid,'create_reminder',args))
        self.assertEqual(len(self.client.get(f"/items/{task['id']}/reminders",headers=self.headers_a).json()),1)
        response=self.undo(cid,action['action_id']);self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(self.client.get(f"/items/{task['id']}/reminders",headers=self.headers_a).json(),[])

    def test_scheduling_ai_read_tools_and_dates(self):
        with patch('backend.recurrence.now',return_value=STAMP),patch('backend.organization.now',return_value=STAMP):
            task=self.task(schedule());routine=self.routine(schedule())
            chat=Chat(self.pool,self.a)
            for name,args in [('get_task_recurrence',{'item_id':task['id']}),('get_routine',{'routine_id':routine['id']}),('find_routines',{}),('list_reminders',{'item_id':task['id']}),('find_items',{'due_from':'2026-12-05','due_through':'2026-12-05','section':'in_focus'})]:
                result=chat.read(name,json.dumps(args),'America/New_York');self.assertTrue(result['ok'],result)
                if name=='find_items':self.assertEqual(result['data']['records'][0]['id'],task['id'])

    def test_scheduling_ai_edit_pause_mark_and_safe_undo(self):
        with patch('backend.recurrence.now',return_value=STAMP):
            row=self.routine();cid=self.conversation()
            args={'action_key':'pause','scope':'specific','assumptions':[],'routine_id':row['id'],'expected_revision':row['revision'],'changes':[{'field':'paused','value':True}]}
            action=self.action(self.ai(cid,'update_routine',args))
            self.assertEqual(self.undo(cid,action['action_id']).status_code,200)
            current=self.client.get(f"/routines/{row['id']}",headers=self.headers_a).json()
            self.assertFalse(current['paused'])
            args={'action_key':'mark','scope':'specific','assumptions':[],'routine_id':row['id'],'expected_revision':current['revision'],'rule_id':None,'occurrence_date':None,'status':'completed'}
            action=self.action(self.ai(cid,'mark_routine',args))
            undo=self.undo(cid,action['action_id']);self.assertEqual(undo.status_code,200,undo.text)
            current=self.client.get(f"/routines/{row['id']}",headers=self.headers_a).json()
            self.assertIsNone(current['last_completed_at'])
            args={'action_key':'rename','scope':'specific','assumptions':[],'routine_id':row['id'],'expected_revision':current['revision'],'changes':[{'field':'title','value':'Renamed'}]}
            action=self.action(self.ai(cid,'update_routine',args))
            latest=self.client.get(f"/routines/{row['id']}",headers=self.headers_a).json()
            self.client.patch(f"/routines/{row['id']}",headers=self.headers_a,json={'expected_revision':latest['revision'],'description':'Newer work'})
            blocked=self.undo(cid,action['action_id']);self.assertEqual(blocked.status_code,409)

    def test_scheduling_conversion_conflict_edit_remove_and_undo(self):
        with patch('backend.recurrence.now',return_value=STAMP):
            response=self.client.post('/items',headers=self.headers_a,json={'title':'Dated task','type':'task','due_date':'2026-12-06'})
            row=response.json();cid=self.conversation()
            data={'expected_revision':row['revision'],'schedule':schedule()}
            conflict=self.client.put(f"/items/{row['id']}/recurrence",headers=self.headers_a,json=data)
            self.assertEqual(conflict.status_code,409,conflict.text)
            self.assertEqual(conflict.json()['detail']['code'],'due_conflict')
            args={'action_key':'recur','scope':'specific','assumptions':[],'item_id':row['id'],'expected_revision':row['revision'],'schedule':schedule(),'replace_existing_due':True}
            action=self.action(self.ai(cid,'set_task_recurrence',args))
            undone=self.undo(cid,action['action_id']);self.assertEqual(undone.status_code,200,undone.text)
            restored=self.client.get(f"/items/{row['id']}",headers=self.headers_a).json()
            self.assertEqual(restored['due_date'],'2026-12-06');self.assertIsNone(restored['recurrence'])
            data={'expected_revision':restored['revision'],'schedule':schedule(),'replace_existing_due':True}
            converted=self.client.put(f"/items/{row['id']}/recurrence",headers=self.headers_a,json=data).json()
            removed=self.client.put(f"/items/{row['id']}/recurrence",headers=self.headers_a,json={'expected_revision':converted['revision'],'schedule':None})
            self.assertEqual(removed.status_code,200,removed.text)
            ordinary=self.client.get(f"/items/{row['id']}",headers=self.headers_a).json()
            self.assertIsNone(ordinary['due_date']);self.assertIsNone(ordinary['due_at'])

    def test_scheduling_overdue_skip_and_dst_history(self):
        with patch('backend.recurrence.now',return_value=datetime(2026,3,9,16,tzinfo=timezone.utc)):
            row=self.routine(schedule('daily','2026-03-01',scheduled_time='02:30'))
            target=row['outstanding'];self.assertEqual(target['occurrence_date'],'2026-03-09')
            result=self.client.post(f"/routines/{row['id']}/occurrences",headers=self.headers_a,json={'request_id':str(uuid4()),'expected_revision':row['revision'],'rule_id':target['rule_id'],'occurrence_date':target['occurrence_date'],'status':'skipped'})
            self.assertEqual(result.status_code,200,result.text)
            history=self.client.get(f"/routines/{row['id']}/history?start=2026-03-07&end=2026-03-09",headers=self.headers_a).json()
            gap=next(mark for mark in history if mark['occurrence_date']=='2026-03-08')
            self.assertEqual(datetime.fromisoformat(gap['scheduled_at']),datetime(2026,3,8,7,30,tzinfo=timezone.utc))
            self.assertEqual(history[0]['status'],'skipped')

    def test_scheduling_bulk_tasks_routine_and_linked_reminder(self):
        from backend.postgres.tests.chat_checks import proposal
        with patch('backend.recurrence.now',return_value=STAMP):
            cid=self.conversation()
            task=proposal('task');task['item']['due_date']=None;task['item']['recurrence_schedule']=schedule('monthly',day_of_month=1)
            args={'proposals':[{'operation':'create_item','item':task},{'operation':'create_routine','routine':{'action_key':'routine','scope':'broad','assumptions':[],'routine':{'title':'Study','schedule':schedule()}}},{'operation':'create_reminder','reminder':{'action_key':'remind','scope':'broad','assumptions':[],'item_id':None,'item_action_key':'task','reminder':{'remind_date':'2026-12-05','timezone':'UTC'}}}]}
            result=self.ai(cid,'propose_creation_batch',args)
            question=next(block for block in result['assistant_message']['envelope']['blocks'] if block['type']=='interaction')
            self.assertEqual(self.client.get('/items',headers=self.headers_a).json(),[])
            confirmed,_=self.confirm(cid,question)
            blocks=[block for block in confirmed.json()['assistant_message']['envelope']['blocks'] if block['type']=='action_result']
            self.assertEqual(len(blocks),3)
            self.assertTrue(all(block['status']=='succeeded' for block in blocks),blocks)
            task=next(block for block in blocks if block['operation']=='create_item')
            self.assertEqual(len(self.client.get(f"/items/{task['resource_id']}/reminders",headers=self.headers_a).json()),1)
            response=self.client.post(f"/chat/conversations/{cid}/turns/{task['source_turn_id']}/undo",headers=self.headers_a,json={'request_id':str(uuid4())})
            self.assertEqual(response.status_code,200,response.text)
            self.assertEqual(self.client.get('/items',headers=self.headers_a).json(),[])
            self.assertEqual(self.client.get('/routines',headers=self.headers_a).json(),[])

    def test_scheduling_owner_foreign_keys_and_concurrent_edits(self):
        from psycopg.errors import ForeignKeyViolation
        row=self.routine()
        with self.assertRaises(ForeignKeyViolation):
            with owned_transaction(self.pool,self.b) as conn:
                conn.execute('INSERT INTO app.recurrence_rules(id,owner_id,routine_id,schedule,valid_from) VALUES(%s,%s,%s,%s,now())',(uuid4().hex,self.b.id,row['id'],__import__('psycopg').types.json.Jsonb(schedule())))
        body={'expected_revision':row['revision'],'title':'Edited once'}
        with ThreadPoolExecutor(max_workers=2) as workers:
            results=list(workers.map(lambda _:self.client.patch(f"/routines/{row['id']}",headers=self.headers_a,json=body).status_code,range(2)))
        self.assertEqual(sorted(results),[200,409])
        private=self.client.get('/routines',headers=self.headers_b)
        self.assertEqual(private.json(),[])
