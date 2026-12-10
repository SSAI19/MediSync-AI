"""Pydantic schemas for the grounded MediSync Intelligence Assistant."""

from typing import Literal

from pydantic import BaseModel, Field, field_validator

AssistantContentType = Literal[
    "VERIFIED_DATA",
    "FORECAST",
    "RECOMMENDATION",
    "HYPOTHETICAL_SIMULATION",
    "POLICY_REFUSAL",
]

SourceType = Literal[
    "INVENTORY",
    "STOCKOUT_FORECAST",
    "EXPIRY_ANALYSIS",
    "REDISTRIBUTION_RECOMMENDATION",
    "PROCUREMENT_RECOMMENDATION",
    "FACILITY_SUMMARY",
]


class AssistantHistoryTurn(BaseModel):
    """Single prior conversation turn supplied by the client."""

    role: Literal["user", "assistant"]
    content: str = Field(..., min_length=1, max_length=1500)

    @field_validator("content")
    @classmethod
    def strip_non_empty(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("History message content cannot be blank.")
        return cleaned


class AssistantChatRequest(BaseModel):
    """Validated chat request to MediSync Intelligence Assistant."""

    message: str = Field(..., min_length=1, max_length=1200)
    history: list[AssistantHistoryTurn] = Field(default_factory=list, max_length=12)
    facility_id: int | None = Field(default=None, gt=0)
    medicine_id: int | None = Field(default=None, gt=0)
    conversation_id: str | None = Field(default=None, max_length=64)

    @field_validator("message")
    @classmethod
    def validate_message_not_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Assistant message cannot be empty or whitespace.")
        return cleaned


class AssistantSourceReference(BaseModel):
    """Verified backend source record backing an assistant response."""

    source_type: SourceType
    label: str
    record_id: int | None = None
    facility_id: int | None = None
    facility_code: str | None = None
    medicine_id: int | None = None
    medicine_code: str | None = None
    summary: str


class AssistantContextMetadata(BaseModel):
    """Safe metadata describing what backend context was retrieved."""

    intent: str
    scoped_facility_id: int | None = None
    retrieval_tools_used: list[str] = []
    retrieved_record_count: int = 0
    is_hypothetical_simulation: bool = False
    policy_blocked: bool = False


class AssistantChatResponse(BaseModel):
    """Grounded assistant response including verified source references and warnings."""

    reply: str
    sources: list[AssistantSourceReference] = []
    content_types: list[AssistantContentType] = []
    warnings: list[str] = []
    provider_status: Literal["READY", "POLICY_GUARDRAIL", "NOT_CONFIGURED", "DISABLED"]
    model: str | None = None
    context_metadata: AssistantContextMetadata


class AssistantStatusResponse(BaseModel):
    """Safe configuration/readiness status for MediSync Intelligence Assistant."""

    assistant_name: str = "MediSync Intelligence Assistant"
    tagline: str = "Ask. Understand. Act with confidence."
    enabled: bool
    configured: bool
    provider: str = "google-gemini"
    model: str
    status: Literal["READY", "NOT_CONFIGURED", "DISABLED"]
    message: str
