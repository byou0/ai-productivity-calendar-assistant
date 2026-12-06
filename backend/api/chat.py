"""Persistent Chat endpoints, history management, and validated agent actions."""

from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, Response

from backend.chat_schemas import ConversationCreate, ConversationDetail, ConversationSummary, MessageCreate, MessageEdit, UndoRequest, RetryRequest, TurnResponse
from backend.repositories import conversations as repository
from backend.services import chat as service
from backend.services import message_edits, undo
from backend.ai import calendar_tools


router = APIRouter(prefix="/chat", tags=["chat"])


def checked(call, *args):
    try:
        return call(*args)
    except repository.ChatNotFound as error:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": str(error)}) from None
    except repository.ChatConflict as error:
        raise HTTPException(status_code=409, detail={"code": error.code, "message": error.message}) from None


@router.post("/conversations", response_model=ConversationSummary)
def create_conversation(body: ConversationCreate):
    return repository.create_conversation(str(body.client_conversation_id), body.is_temporary)


@router.get("/conversations", response_model=list[ConversationSummary])
def list_conversations():
    return repository.list_conversations()


@router.get("/conversations/{conversation_id}", response_model=ConversationDetail)
def get_conversation(conversation_id: UUID):
    return checked(repository.get_conversation, str(conversation_id))


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete_conversation(conversation_id: UUID):
    checked(repository.delete_conversation, str(conversation_id))
    return Response(status_code=204)


@router.post('/conversations/{conversation_id}/retire', status_code=204)
def retire_conversation(conversation_id: UUID):
    checked(repository.retire_conversation, str(conversation_id))
    return Response(status_code=204)


@router.post('/conversations/{conversation_id}/promote', response_model=ConversationSummary)
def promote_conversation(conversation_id: UUID):
    return checked(repository.promote_conversation, str(conversation_id))


@router.post("/conversations/{conversation_id}/messages", response_model=TurnResponse)
def submit_message(conversation_id: UUID, body: MessageCreate, response: Response, request: Request):
    with calendar_tools.request_scope(request):
        result = checked(service.submit, str(conversation_id), body)
    response.status_code = 202 if result["status"] == "processing" else 200
    return result


@router.post('/conversations/{conversation_id}/messages/{message_id}/edit', response_model=TurnResponse)
def edit_message(conversation_id: UUID, message_id: UUID, body: MessageEdit, response: Response, request: Request):
    with calendar_tools.request_scope(request):
        result = checked(lambda: service.process_claim(*message_edits.claim(str(conversation_id), str(message_id), body)))
    response.status_code = 202 if result['status'] == 'processing' else 200
    return result


@router.post('/conversations/{conversation_id}/actions/{action_id}/undo')
def undo_action(conversation_id: UUID, action_id: UUID, body: UndoRequest, request: Request):
    with calendar_tools.request_scope(request):
        return checked(lambda: undo.undo(str(conversation_id), str(body.request_id), action_id=str(action_id)))


@router.post('/conversations/{conversation_id}/turns/{turn_id}/undo')
def undo_turn(conversation_id: UUID, turn_id: UUID, body: UndoRequest):
    return checked(lambda: undo.undo(str(conversation_id), str(body.request_id), turn_id=str(turn_id)))


@router.post("/conversations/{conversation_id}/turns/{turn_id}/retry", response_model=TurnResponse)
def retry_message(conversation_id: UUID, turn_id: UUID, body: RetryRequest, response: Response, request: Request):
    with calendar_tools.request_scope(request):
        result = checked(service.retry, str(conversation_id), str(turn_id), str(body.retry_request_id))
    response.status_code = 202 if result["status"] == "processing" else 200
    return result
