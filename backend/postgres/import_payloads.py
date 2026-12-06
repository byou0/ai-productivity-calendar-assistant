"""Field-aware historical ID remapping. Never rewrites conversational text."""
import copy
from uuid import UUID, uuid5

FIELDS = {
    'item_id':'items','routine_id':'routines','reminder_id':'reminders',
    'capture_id':'captures','source_capture_id':'captures','rule_id':'recurrence_rules',
    'conversation_id':'conversations','turn_id':'chat_turns','source_turn_id':'chat_turns',
    'message_id':'chat_messages','user_message_id':'chat_messages','assistant_message_id':'chat_messages',
    'original_message_id':'chat_messages','original_turn_id':'chat_turns',
    'replacement_turn_id':'chat_turns','resolved_by':'chat_turns','superseded_by':'chat_turns',
    'action_id':'agent_actions','interaction_id':'agent_interactions',
    'selected_item_id':'items','selected_routine_id':'routines','selected_reminder_id':'reminders',
}
LISTS = {'undone_action_ids':'agent_actions','action_ids':'agent_actions','candidate_item_ids':'items',
         'candidate_routine_ids':'routines','candidate_reminder_ids':'reminders'}
SECRETS = {'credentials','access_token','refresh_token','id_token','client_secret',
           'authorization','api_key','password','verifier','code_verifier'}


def resource(operation):
    if 'calendar' in operation: return 'external_calendar'
    if 'reminder' in operation: return 'reminders'
    if 'routine' in operation: return 'routines'
    return 'items'


class Remapper:
    def __init__(self, namespace, mappings=None):
        self.namespace=UUID(str(namespace));self.maps=mappings or {};self.warnings=[]

    def generated(self, entity, ident):
        if ident is None:return None
        mapping=self.maps.setdefault(entity,{})
        return mapping.setdefault(str(ident),str(uuid5(self.namespace,entity+':'+str(ident))))

    def reference(self, entity, ident, path):
        if ident is None:return None
        found=self.maps.get(entity,{}).get(str(ident))
        if found is None and entity=='chat_turns':found=self.maps.get('sqlite_resolver_turns',{}).get(str(ident))
        if found is None:
            self.warnings.append({'entity':entity,'path':path,'reason':'Historical reference has no imported live target; original is retained in the archive.'})
        return found

    def rewrite(self, value, context=None, path='payload'):
        if isinstance(value,list):return [self.rewrite(x,context,f'{path}[]') for x in value]
        if not isinstance(value,dict):return value
        # Resource kind is supplied by the containing operation, never inferred from text.
        if value.get('operation'):context=resource(value['operation'])
        if value.get('resource_kind') in ('item','routine','reminder','calendar_event'):
            context={'item':'items','routine':'routines','reminder':'reminders','calendar_event':'external_calendar'}[value['resource_kind']]
        output={}
        for key,item in value.items():
            here=path+'.'+key
            if key.lower() in SECRETS:
                self.warnings.append({'path':here,'reason':'Secret-bearing field omitted.'});continue
            if key=='controls':output[key]=[];continue
            if key in FIELDS:output[key]=self.reference(FIELDS[key],item,here);continue
            if key in LISTS:
                output[key]=[self.reference(LISTS[key],x,here) for x in item];continue
            if key in ('id','resource_id') and context:
                output[key]=self.reference(context,item,here);continue
            if key in ('request_id','client_message_id','call_id'):
                output[key]=self.generated('requests',item);continue
            if key.endswith('_id') and item is not None:
                output[key]=None
                self.warnings.append({'path':here,'reason':'Unsupported/external identifier kept only in original archival metadata.'})
                continue
            if key=='candidate_revisions' and isinstance(item,dict):
                # These are inert historical candidates, not executable revision claims.
                output[key]={}
                if item:self.warnings.append({'path':here,'reason':'Inert historical candidate revisions preserved in original archive only.'})
                continue
            nested={'items':'items','item':'items','routines':'routines','routine':'routines',
                    'reminders':'reminders','reminder':'reminders','rules':'recurrence_rules',
                    'marks':'recurrence_marks','capture':'captures'}.get(key,context)
            output[key]=self.rewrite(item,nested,here)
        return output


def scrub(value):
    """Archive original IDs and history, excluding secret-bearing structured fields."""
    if isinstance(value,list):return [scrub(x) for x in value]
    if isinstance(value,dict):return {k:scrub(v) for k,v in value.items() if k.lower() not in SECRETS}
    return value


def archived_envelope(value):
    result=copy.deepcopy(value)
    for block in result.get('blocks',[]):
        block['controls']=[] if block.get('type') in ('interaction','action_result') else block.get('controls',[])
        if block.get('type') not in ('interaction','action_result'):block.pop('controls',None)
        if block.get('type')=='interaction' and block.get('status')=='pending':block['status']='cancelled'
        if block.get('type')=='action_result' and block.get('status') in ('processing','pending_confirmation'):
            block['status']='cancelled'
        if block.get('type')=='error':block['retryable']=False
    return result
