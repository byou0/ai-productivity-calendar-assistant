"""Persistent Chat endpoints, history management, and validated agent actions."""

from uuid import UUID

from fastapi import APIRouter, HTTPException, Response

from backend.chat_schemas import ConversationCreate, ConversationDetail, ConversationSummary, MessageCreate, RetryRequest, TurnResponse
from backend.repositories import conversations as repository
from backend.services import chat as service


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


@router.post('/conversations/{conversation_id}/promote', response_model=ConversationSummary)
def promote_conversation(conversation_id: UUID):
    return checked(repository.promote_conversation, str(conversation_id))


@router.post("/conversations/{conversation_id}/messages", response_model=TurnResponse)
def submit_message(conversation_id: UUID, body: MessageCreate, response: Response):
    result = checked(service.submit, str(conversation_id), body)
    response.status_code = 202 if result["status"] == "processing" else 200
    return result


@router.post("/conversations/{conversation_id}/turns/{turn_id}/retry", response_model=TurnResponse)
def retry_message(conversation_id: UUID, turn_id: UUID, body: RetryRequest, response: Response):
    result = checked(service.retry, str(conversation_id), str(turn_id), str(body.retry_request_id))
    response.status_code = 202 if result["status"] == "processing" else 200
    return result
