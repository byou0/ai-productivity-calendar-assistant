"""Synthetic SQLite workspace; no real account data or provider calls."""
from contextlib import closing
import json
from unittest.mock import patch
from uuid import uuid4
from backend import database


def fixture(path):
    stamp='2026-12-01T12:00:00+00:00'
    ids={key:str(uuid4()) for key in ('permanent','temporary','turn','temp_turn','user','assistant','temp_user','temp_assistant','rule','routine_rule','mark','deleted_mark','passive_mark','action','interaction')}
    with patch.dict('os.environ',{'DATABASE_URL':''}),patch.object(database,'DATABASE_PATH',path):
        database.initialize_database()
        with closing(database.get_connection()) as c,c:
            c.execute('INSERT INTO captures(id,text,created_at) VALUES(1,?,?)',('Original capture',stamp))
            for ident,kind in ((1,'task'),(2,'note')):
                c.execute('''INSERT INTO items(id,title,type,section,priority,capture_id,created_at,updated_at,revision,section_origin,section_mode)
                    VALUES(?,?,?,'on_horizon','high',1,?,?,?,'explicit','manual')''',(ident,'Synthetic '+kind,kind,stamp,stamp,'revision-'+str(ident)))
            schedule={'frequency':'monthly','day_of_month':31,'start_date':'2026-01-31','weekdays':[], 'scheduled_time':None,'timezone':'America/New_York'}
            weekly={'frequency':'weekly','day_of_month':None,'start_date':'2026-12-05','weekdays':[], 'scheduled_time':'10:00:00','timezone':'America/New_York'}
            for ident,rule in ((1,weekly),(2,None)):
                c.execute('INSERT INTO routines(id,title,paused,schedule,revision,created_at,updated_at,show_in_overview) VALUES(?,?,0,?,?,?,?,1)',
                          (ident,'Synthetic routine '+str(ident),json.dumps(rule) if rule else None,'routine-rev-'+str(ident),stamp,stamp))
            c.execute('INSERT INTO recurrence_rules(id,item_id,schedule,valid_from) VALUES(?,1,?,?)',(ids['rule'],json.dumps(schedule),stamp))
            c.execute('INSERT INTO recurrence_rules(id,routine_id,schedule,valid_from) VALUES(?,1,?,?)',(ids['routine_rule'],json.dumps(weekly),stamp))
            for key,day,deleted in (('mark','2026-01-31',None),('deleted_mark','2026-02-28',stamp)):
                c.execute("INSERT INTO recurrence_marks(id,item_id,rule_id,occurrence_date,status,marked_at,request_id,fingerprint,deleted_at) VALUES(?,1,?,?,'completed',?,?,?,?)",
                    (ids[key],ids['rule'],day,stamp,str(uuid4()),json.dumps({'rule_id':ids['rule'],'occurrence_date':day,'status':'completed'}),deleted))
            c.execute("INSERT INTO recurrence_marks(id,routine_id,status,marked_at,request_id,fingerprint) VALUES(?,2,'completed',?,?,'{}')",(ids['passive_mark'],stamp,str(uuid4())))
            c.execute("INSERT INTO reminders(id,item_id,remind_date,status,created_at,updated_at,revision,timezone) VALUES(1,1,'2026-12-05','pending',?,?,'date-rev','America/New_York')",(stamp,stamp))
            c.execute("INSERT INTO reminders(id,item_id,remind_at,status,created_at,updated_at,revision,timezone) VALUES(2,2,?,'pending',?,?,'time-rev','America/New_York')",(stamp,stamp,stamp))
            for label,temporary in (('permanent',0),('temporary',1)):
                c.execute('INSERT INTO conversations(id,title,created_at,updated_at,is_temporary) VALUES(?,?,?,?,?)',(ids[label],'Synthetic conversation',stamp,stamp,temporary))
                turn,user,assistant=('turn','user','assistant') if not temporary else ('temp_turn','temp_user','temp_assistant')
                c.execute('''INSERT INTO chat_turns(id,conversation_id,client_message_id,user_message_id,assistant_message_id,timezone,source,status,created_at,source_capture_id)
                    VALUES(?,?,?,?,?,'America/New_York','quick_capture','succeeded',?,1)''',(ids[turn],ids[label],str(uuid4()),ids[user],ids[assistant],stamp))
                envelope={'schema_version':'1.0','conversation_id':ids[label],'turn_id':ids[turn],'message_id':ids[assistant],
                    'blocks':[{'type':'text','text':'Historical result'},{'type':'error','code':'historical','message':'Historical failure','retryable':True}]}
                for key,role in ((user,'user'),(assistant,'assistant')):
                    c.execute('INSERT INTO chat_messages(id,conversation_id,turn_id,role,text,envelope,created_at) VALUES(?,?,?,?,?,?,?)',
                        (ids[key],ids[label],ids[turn],role,'Historical '+role,json.dumps(envelope) if role=='assistant' else None,stamp))
            c.execute("INSERT INTO agent_actions(id,turn_id,action_key,operation,arguments,attempt,status,result,created_at) VALUES(?,?,'create','create_item',?,1,'succeeded',?,?)",
                (ids['action'],ids['turn'],json.dumps({'item_id':1,'item':{'title':'Synthetic task'}}),json.dumps({'resource_id':1,'after':{'id':1,'capture_id':1,'title':'Synthetic task'}}),stamp))
            c.execute("INSERT INTO agent_interactions(id,conversation_id,turn_id,kind,status,question,payload,created_at,resolved_by) VALUES(?,?,?,'clarification','resolved','Historical question',?,?,?)",
                (ids['interaction'],ids['permanent'],ids['turn'],json.dumps({'candidate_item_ids':[1],'controls':[{'id':'old-control','label':'Choose'}]}),stamp,ids['user']))
            c.execute('INSERT INTO chat_tool_executions(id,turn_id,attempt,call_id,name,arguments,result,created_at) VALUES(?,?,1,?,?,?, ?,?)',
                (str(uuid4()),ids['turn'],str(uuid4()),'get_item',json.dumps({'item_id':1}),json.dumps({'ok':True,'data':{'id':1,'title':'Synthetic task'}}),stamp))
            c.execute('INSERT INTO chat_retry_requests(turn_id,request_id) VALUES(?,?)',(ids['turn'],str(uuid4())))
            c.execute('INSERT INTO agent_undo_requests(conversation_id,request_id,target,result,created_at) VALUES(?,?,?,?,?)',
                (ids['permanent'],str(uuid4()),'action:'+ids['action'],json.dumps({'undone_action_ids':[ids['action']]}),stamp))
            c.execute("INSERT INTO calendar_accounts(id,generation,credentials,needs_authorization) VALUES('local','generation','DO-NOT-IMPORT',0)")
    return ids
