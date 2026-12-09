"""Persistent chat transport and the initial approved text/error envelope."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from backend.notification_schemas import ConfirmReminder


class ChatModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ConversationCreate(ChatModel):
    client_conversation_id: UUID
    is_temporary: bool = False


class CreationChoice(ChatModel):
    action_id: UUID
    included: bool = True
    title: str | None = Field(default=None, min_length=1, max_length=500)


class MessageCreate(ChatModel):
    client_message_id: UUID
    text: str = Field(min_length=1, max_length=8000)
    timezone: str = "UTC"
    source: Literal["chat", "quick_capture"] = "chat"
    interaction_id: UUID | None = None
    control_id: UUID | None = None
    reminder_choices: list[ConfirmReminder] = Field(default_factory=list, max_length=20)
    creation_choices: list[CreationChoice] = Field(default_factory=list, max_length=20)

    @model_validator(mode='after')
    def control_pair(self):
        if (self.interaction_id is None) != (self.control_id is None):
            raise ValueError('Interaction and control IDs must be supplied together')
        if (self.reminder_choices or self.creation_choices) and not self.interaction_id:
            raise ValueError('Reminder choices belong to an existing confirmation.')
        return self

    @field_validator("text")
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError("Message must not be blank")
        return value  # Store original text, including whitespace.

    @field_validator("timezone")
    @classmethod
    def known_timezone(cls, value):
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("Use a valid IANA timezone") from None
        return value


class RetryRequest(ChatModel):
    retry_request_id: UUID


class MessageEdit(ChatModel):
    request_id: UUID
    text: str = Field(min_length=1, max_length=8000)
    expected_attempt: int = Field(ge=1)
    @field_validator('text')
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError('Message must not be blank')
        return value


class UndoRequest(ChatModel):
    request_id: UUID


class TextBlock(ChatModel):
    type: Literal["text"] = "text"
    text: str


class ErrorBlock(ChatModel):
    type: Literal["error"] = "error"
    code: str
    message: str
    retryable: bool


class ActionResultBlock(ChatModel):
    type: Literal['action_result'] = 'action_result'
    action_id: str
    source_turn_id: str | None = None
    operation: str
    status: Literal['succeeded', 'failed', 'pending_confirmation', 'cancelled', 'processing']
    outcome: Literal['skipped', 'uncertain'] | None = None
    summary: str
    resource_kind: Literal['item', 'reminder', 'calendar_event', 'routine']
    resource_id: int | str | None = None
    undone: bool = False
    before: dict | None = None
    after: dict | None = None
    assumptions: list[dict] = []
    error: dict | None = None
    controls: list[dict] = []
    notification: dict | None = None


class InteractionBlock(ChatModel):
    type: Literal['interaction'] = 'interaction'
    interaction_id: str
    kind: Literal['confirmation', 'clarification']
    status: Literal['pending', 'resolved', 'cancelled', 'expired']
    question: str
    controls: list[dict]
    known_intent: str | None = None
    missing_fields: list[str] = []
    preview: list[dict] = []
    invalid_items: list[dict] = []
    decision: Literal['confirm', 'cancel', 'answer'] | None = None


class AssistantTurn(ChatModel):
    schema_version: Literal["1.0"] = "1.0"
    conversation_id: UUID
    turn_id: UUID
    message_id: UUID
    source_capture_id: int | None = None
    blocks: list[Annotated[TextBlock | ErrorBlock | ActionResultBlock | InteractionBlock, Field(discriminator="type")]]


class ChatMessage(ChatModel):
    client_message_id: UUID
    id: UUID
    turn_id: UUID
    role: Literal["user", "assistant"]
    text: str
    created_at: datetime
    status: Literal["processing", "succeeded", "failed"]
    attempt: int
    envelope: AssistantTurn | None


class ConversationSummary(ChatModel):
    id: UUID
    is_temporary: bool = False
    last_user_activity_at: datetime | None = None
    retired_at: datetime | None = None
    history_deleted_at: datetime | None = None
    temporary_managed: bool = False
    archived_import_id: UUID | None = None
    title: str
    created_at: datetime
    updated_at: datetime


class ConversationDetail(ConversationSummary):
    messages: list[ChatMessage]


class TurnResponse(ChatModel):
    status: Literal["processing", "succeeded", "failed"]
    user_message: ChatMessage
    assistant_message: ChatMessage
