"""Authenticated existing Chat HTTP contracts backed exclusively by PostgreSQL."""
from uuid import UUID
from fastapi import APIRouter, Depends, Response, HTTPException
from psycopg import Error as DatabaseError
from psycopg_pool import PoolTimeout
from backend.services.records import RecordConflict
from backend.chat_schemas import ConversationCreate, ConversationSummary, ConversationDetail, MessageCreate, TurnResponse, RetryRequest, UndoRequest
from backend.postgres.chat import Chat


def router(verifier, database):
    routes = APIRouter(prefix='/chat',tags=['chat'])
    def service(user=Depends(verifier),pool=Depends(database)):
        return Chat(pool,user)
    def checked(call,*args):
        try: return call(*args)
        except RecordConflict as error:
            raise HTTPException(409,str(error)) from None
        except (DatabaseError,PoolTimeout):
            raise HTTPException(503,'Chat persistence is temporarily unavailable. Reload saved state before retrying.') from None

    @routes.post('/conversations',response_model=ConversationSummary)
    def create(body: ConversationCreate,chat=Depends(service)):
        return checked(chat.store.create,body.client_conversation_id,body.is_temporary)
    @routes.get('/conversations',response_model=list[ConversationSummary])
    def listing(chat=Depends(service)):
        return checked(chat.store.listing)
    @routes.get('/conversations/{cid}',response_model=ConversationDetail)
    def detail(cid: UUID,chat=Depends(service)):
        return checked(chat.store.detail,cid)
    @routes.delete('/conversations/{cid}',status_code=204)
    def delete(cid: UUID,chat=Depends(service)):
        checked(chat.store.delete,cid)
        return Response(status_code=204)
    @routes.post('/conversations/{cid}/retire',status_code=204)
    def retire(cid: UUID,chat=Depends(service)):
        checked(chat.store.retire,cid)
        return Response(status_code=204)
    @routes.post('/conversations/{cid}/promote',response_model=ConversationSummary)
    def promote(cid: UUID,chat=Depends(service)):
        return checked(chat.store.promote,cid)
    @routes.post('/conversations/{cid}/messages',response_model=TurnResponse)
    def submit(cid: UUID,body: MessageCreate,response: Response,chat=Depends(service)):
        result = checked(chat.submit,cid,body)
        response.status_code = 202 if result['status']=='processing' else 200
        return result
    @routes.post('/conversations/{cid}/turns/{tid}/retry',response_model=TurnResponse)
    def retry(cid: UUID,tid: UUID,body: RetryRequest,response: Response,chat=Depends(service)):
        result = checked(chat.retry,cid,tid,body.retry_request_id)
        response.status_code = 202 if result['status']=='processing' else 200
        return result
    @routes.post('/conversations/{cid}/actions/{aid}/undo')
    def undo_action(cid: UUID,aid: UUID,body: UndoRequest,chat=Depends(service)):
        return checked(lambda: chat.actions.undo(cid,body.request_id,action_id=aid))
    @routes.post('/conversations/{cid}/turns/{tid}/undo')
    def undo_turn(cid: UUID,tid: UUID,body: UndoRequest,chat=Depends(service)):
        return checked(lambda: chat.actions.undo(cid,body.request_id,turn_id=tid))
    return routes
