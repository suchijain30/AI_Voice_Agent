from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.calls.types import CallStatus


class CallRead(BaseModel):
    id: UUID
    candidate_id: UUID
    provider: str
    provider_call_id: str | None
    status: CallStatus
    provider_outcome: str | None
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None
    ended_at: datetime | None

    model_config = ConfigDict(from_attributes=True)


class CallEventRead(BaseModel):
    id: UUID
    call_id: UUID
    provider: str
    provider_event_id: str
    event_type: str
    status: CallStatus
    occurred_at: datetime | None
    received_at: datetime

    model_config = ConfigDict(from_attributes=True)


class BolnaSyncRead(BaseModel):
    call: CallRead
    result_available: bool


class MockEventRequest(BaseModel):
    provider_event_id: str = Field(min_length=1, max_length=200)
    event_type: str = Field(min_length=1, max_length=100)
    status: CallStatus
    occurred_at: datetime | None = None


class BolnaAgentStatusRead(BaseModel):
    configured: bool
    agent_id: str | None = None
    source: str | None = None
    api_key_configured: bool
    calls_enabled: bool
    agent_name: str | None = None
    company_name: str | None = None
    state: str | None = None
    version_id: str | None = None
    created_at: datetime | None = None
    llm_provider: str | None = None
    llm_model: str | None = None
    transcriber_provider: str | None = None
    transcriber_language: str | None = None
    language_mode: str | None = None
    languages: list[str] = Field(default_factory=list)
    supported_languages: dict[str, str] = Field(default_factory=dict)
    synthesizer_provider: str | None = None
    telephony_provider: str | None = None
    call_summary_enabled: bool | None = None
    agents: list[dict] = Field(default_factory=list)


class BolnaAgentSelectRequest(BaseModel):
    agent_id: str = Field(min_length=1, max_length=128)


class BolnaAgentCreateResponse(BaseModel):
    status: str
    agent_id: str
    state: str
    version_id: str | None = None
    agent_name: str
    company_name: str
    created_at: datetime


class BolnaPhoneNumberSelectRequest(BaseModel):
    phone_number: str = Field(min_length=4, max_length=32)


class BolnaTelephonyReadinessRead(BaseModel):
    api_key_configured: bool
    agent_configured: bool
    agent_id: str | None = None
    agent_name: str | None = None
    agent_status: str | None = None
    remote_agent_found: bool | None = None
    agent_telephony_provider: str | None = None
    phone_number_configured: bool
    phone_numbers: list[dict] = Field(default_factory=list)
    selected_phone_number: str | None = None
    selected_phone_telephony_provider: str | None = None
    exotel_connected: bool | None = None
    account_providers: list[str] = Field(default_factory=list)
    calls_enabled: bool
    ready_for_test_call: bool
    blockers: list[str] = Field(default_factory=list)
    discovery_error: str | None = None
