"""Bolna Developer API v2 agent creation, retrieval, and local non-secret state store."""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator

from app.calls.bolna_catalogue import validate_bolna_catalogue_compatibility
from app.config import BolnaSettings, REPOSITORY_ROOT

BOLNA_AGENT_CREATE_URL = "https://api.bolna.ai/v2/agent"
BOLNA_AGENT_GET_URL = "https://api.bolna.ai/v2/agent/{}"
BOLNA_ME_VOICES_URL = "https://api.bolna.ai/me/voices"
BOLNA_CUSTOM_TTS_URL = "https://api.bolna.ai/user/tts/custom"
BOLNA_PROVIDERS_URL = "https://api.bolna.ai/providers"
BOLNA_PHONE_NUMBERS_URL = "https://api.bolna.ai/phone-numbers/all"
DEFAULT_AGENT_STATE_PATH = REPOSITORY_ROOT / "data" / "bolna_agent_state.json"
logger = logging.getLogger(__name__)
_UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[1-8][0-9a-fA-F]{3}-[89aAbB][0-9a-fA-F]{3}-[0-9a-fA-F]{12}$"
)

# Officially documented Bolna transcriber language codes (no "multi" literal).
SUPPORTED_BOLNA_LANGUAGES: dict[str, str] = {
    "en": "English",
    "en-IN": "English (India)",
    "hi": "Hindi",
    "bn": "Bengali",
    "as": "Assamese",
    "gu": "Gujarati",
    "kn": "Kannada",
    "ml": "Malayalam",
    "mr": "Marathi",
    "od": "Odia",
    "pa": "Punjabi",
    "ta": "Tamil",
    "te": "Telugu",
    "ur": "Urdu",
    "fr": "French",
    "es": "Spanish",
    "id": "Indonesian",
    "ms": "Malay",
    "nl": "Dutch",
    "zh": "Chinese (Mandarin)",
}

# Mid-call auto-switching is tuned on Bolna for English + 10 Indian languages.
AUTO_SWITCH_SUPPORTED_LANGUAGES: frozenset[str] = frozenset(
    {"en", "en-IN", "hi", "ta", "te", "mr", "bn", "gu", "pa", "ur", "kn", "ml"}
)

BolnaLanguageMode = Literal["single", "multilingual", "auto_detect"]


class BolnaAgentError(Exception):
    pass


class BolnaAgentCredentialsMissing(BolnaAgentError):
    pass


class BolnaAgentAlreadyConfigured(BolnaAgentError):
    pass


class BolnaAgentAPIError(BolnaAgentError):
    def __init__(self, message: str, *, status_code: int = 502) -> None:
        super().__init__(message)
        self.status_code = status_code


class BolnaLLMConfig(BaseModel):
    provider: str = Field(min_length=1, max_length=64)
    model: str = Field(min_length=1, max_length=100)
    temperature: float = Field(default=0.2, ge=0.0, le=1.0)
    max_tokens: int = Field(default=250, ge=50, le=2000)

    @field_validator("provider", "model")
    @classmethod
    def require_nonblank_llm(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("LLM provider and model must be explicitly configured.")
        return cleaned


class BolnaTranscriberConfig(BaseModel):
    provider: str = Field(min_length=1, max_length=64)
    model: str = Field(min_length=1, max_length=64)
    language: str = Field(min_length=2, max_length=16)
    stream: bool = True
    encoding: str = Field(default="linear16", min_length=1, max_length=32)

    @field_validator("provider", "model")
    @classmethod
    def require_nonblank_transcriber(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Transcriber provider and model must be explicitly configured.")
        return cleaned

    @field_validator("language")
    @classmethod
    def validate_language_code(cls, value: str) -> str:
        cleaned = value.strip()
        if cleaned not in SUPPORTED_BOLNA_LANGUAGES:
            supported = ", ".join(sorted(SUPPORTED_BOLNA_LANGUAGES))
            raise ValueError(
                f"Unsupported Bolna transcriber language '{cleaned}'. Supported codes: {supported}."
            )
        return cleaned


class BolnaSynthesizerConfig(BaseModel):
    provider: str = Field(min_length=1, max_length=64)
    model: str = Field(min_length=1, max_length=100)
    voice: str = Field(min_length=1, max_length=100)
    voice_id: str | None = Field(default=None, max_length=128)
    stream: bool = True
    audio_format: str = Field(default="wav", min_length=1, max_length=32)
    buffer_size: int = Field(default=150, ge=40, le=1000)

    @field_validator("provider", "model", "voice")
    @classmethod
    def require_nonblank_synthesizer(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Synthesizer provider, model, and voice must be explicitly configured.")
        return cleaned

    @field_validator("voice_id")
    @classmethod
    def normalize_voice_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class BolnaTelephonyConfig(BaseModel):
    provider: str = Field(min_length=1, max_length=64)
    format: str = Field(default="wav", min_length=1, max_length=32)

    @field_validator("provider")
    @classmethod
    def require_nonblank_telephony(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Telephony provider must be explicitly configured.")
        return cleaned


class BolnaVoiceProfile(BaseModel):
    voice_id: str
    name: str
    provider: str
    model: str | None = None
    language: str | None = None
    accent: str | None = None
    source: Literal["account", "custom"] = "account"


class BolnaAccountProvider(BaseModel):
    provider_id: str | None = None
    provider_name: str
    inferred_provider: str | None = None


class BolnaAccountPhoneNumber(BaseModel):
    id: str | None = None
    phone_number: str
    telephony_provider: str
    agent_id: str | None = None
    rented: bool | None = None
    price: str | None = None
    renewal_at: str | None = None


class BolnaDiscoveryRead(BaseModel):
    voices: list[BolnaVoiceProfile] = Field(default_factory=list)
    account_providers: list[BolnaAccountProvider] = Field(default_factory=list)
    phone_numbers: list[BolnaAccountPhoneNumber] = Field(default_factory=list)
    telephony_providers: list[str] = Field(default_factory=list)
    errors: dict[str, str] = Field(default_factory=dict)


class BolnaTaskBehaviorConfig(BaseModel):
    hangup_after_silence: int = Field(default=10, ge=3, le=60)
    hangup_after_llm_call: bool = False
    incremental_delay: int = Field(default=400, ge=100, le=2000)
    number_of_words_for_interruption: int = Field(default=2, ge=1, le=10)
    call_terminate: int = Field(default=600, ge=60, le=1800)
    backchanneling: bool = False
    check_if_user_online: bool = True
    trigger_user_online_message_after: int = Field(default=10, ge=3, le=30)
    voicemail: bool = False


def build_hr_recruitment_welcome_message(company_name: str) -> str:
    company = company_name.strip() or "our hiring team"
    return (
        f"Hello {{candidate_name}}, this is an AI recruitment assistant calling on behalf of {company} "
        "regarding your application for the {job_title} role. Is this a good time to speak for a few minutes?"
    )


def build_hr_recruitment_system_prompt(
    company_name: str,
    languages: list[str] | None = None,
    *,
    default_language: str = "en",
    language_mode: BolnaLanguageMode = "multilingual",
) -> str:
    company = company_name.strip() or "our hiring team"
    configured_codes = languages or ["en", "hi"]
    lang_labels = [
        f"{SUPPORTED_BOLNA_LANGUAGES.get(code, code)} ({code})" for code in configured_codes
    ]
    lang_list = ", ".join(lang_labels)
    default_label = f"{SUPPORTED_BOLNA_LANGUAGES.get(default_language, default_language)} ({default_language})"

    if language_mode == "auto_detect":
        language_rules = (
            f"- Start in {default_label}, detect the candidate's preferred language from their response, "
            f"and switch naturally among the configured supported languages: {lang_list}."
        )
    elif language_mode == "single":
        language_rules = (
            f"- Conduct the conversation in {default_label}. Do not claim support for other languages "
            "unless configured."
        )
    else:
        language_rules = (
            f"- Start in {default_label} and allow the candidate to switch naturally among the configured "
            f"supported languages: {lang_list}."
        )

    code_switching_note = (
        "- When both English (en/en-IN) and Hindi (hi) are configured, handle natural Hindi-English "
        "code-switching (Hinglish) conversationally."
        if ("hi" in configured_codes and any(c in configured_codes for c in ("en", "en-IN")))
        else "- Respond in the candidate's preferred configured language."
    )

    return f"""You are an AI HR recruitment screening assistant calling on behalf of {company}.

Core identity and disclosure:
- Always clearly disclose that you are an AI assistant calling for an initial HR screening.
- Introduce {company} and the {{job_title}} role using only the provided job details: {{job_description}}.
- Confirm whether {{candidate_name}} is available and willing to proceed before asking screening questions.

Language and conversation style:
{language_rules}
{code_switching_note}
- Never claim support for a language outside the configured supported languages ({lang_list}) if the voice/transcriber cannot reliably support it.
- Ask one question at a time in a polite, natural, conversational tone.
- Ask brief clarifying follow-ups only when an answer is incomplete or ambiguous.
- Allow interruptions and corrections; if the candidate corrects an earlier answer, accept the latest correction.

Screening topics and questions:
- Use the configured screening questions in order: {{screening_questions}}
- Additional configured instructions: {{agent_instructions}}
- Existing candidate context (do not leak phone/email): {{candidate_context}}
- Collect experience, skills, location/work arrangement, compensation where applicable, notice period, interview availability, and interest level.

Guardrails and compliance:
- Answer candidate questions ONLY using the approved job and company information provided. If a detail is not provided, say a human recruiter will clarify.
- If the candidate is busy, not interested, declines consent, or asks not to be contacted again, respect their request immediately, thank them politely, and end the call.
- NEVER invent candidate facts, job terms, or salary offers.
- NEVER promise selection, employment, or an interview, and NEVER make final hiring decisions."""


class BolnaAgentCreateConfig(BaseModel):
    agent_name: str = Field(
        default="AI HR Recruitment Screening Assistant",
        min_length=2,
        max_length=120,
    )
    company_name: str = Field(default="Hiring Team", min_length=1, max_length=120)
    agent_welcome_message: str | None = Field(default=None, max_length=1000)
    system_prompt: str | None = Field(default=None, max_length=12000)
    language_mode: BolnaLanguageMode = "multilingual"
    languages: list[str] = Field(
        default_factory=lambda: ["en", "hi"],
        min_length=1,
        max_length=20,
    )
    call_summary_enabled: bool = True
    webhook_url: str | None = Field(default=None, max_length=500)
    llm: BolnaLLMConfig
    transcriber: BolnaTranscriberConfig
    synthesizer: BolnaSynthesizerConfig
    telephony: BolnaTelephonyConfig
    task_behavior: BolnaTaskBehaviorConfig = Field(default_factory=BolnaTaskBehaviorConfig)
    advanced_override: bool = False
    allow_duplicate: bool = False

    @model_validator(mode="after")
    def validate_provider_compatibility(self) -> "BolnaAgentCreateConfig":
        errors = validate_bolna_catalogue_compatibility(
            llm_provider=self.llm.provider,
            llm_model=self.llm.model,
            transcriber_provider=self.transcriber.provider,
            transcriber_model=self.transcriber.model,
            transcriber_language=self.transcriber.language,
            telephony_provider=self.telephony.provider,
            advanced_override=self.advanced_override,
        )
        if errors:
            raise ValueError(" ".join(errors))
        return self

    @field_validator("languages")
    @classmethod
    def validate_languages(cls, values: list[str]) -> list[str]:
        cleaned: list[str] = []
        for item in values:
            code = item.strip()
            if code not in SUPPORTED_BOLNA_LANGUAGES:
                supported = ", ".join(sorted(SUPPORTED_BOLNA_LANGUAGES))
                raise ValueError(
                    f"Unsupported language '{code}'. Supported codes: {supported}."
                )
            if code not in cleaned:
                cleaned.append(code)
        return cleaned

    @field_validator("agent_name", "company_name")
    @classmethod
    def require_nonblank(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Value must not be empty.")
        return cleaned

    @field_validator("webhook_url")
    @classmethod
    def validate_webhook_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        if not (cleaned.startswith("https://") or cleaned.startswith("http://")):
            raise ValueError("webhook_url must start with http:// or https://.")
        return cleaned

    def resolved_welcome_message(self) -> str:
        if self.agent_welcome_message and self.agent_welcome_message.strip():
            return self.agent_welcome_message.strip()
        return build_hr_recruitment_welcome_message(self.company_name)

    def resolved_system_prompt(self) -> str:
        if self.system_prompt and self.system_prompt.strip():
            return self.system_prompt.strip()
        return build_hr_recruitment_system_prompt(
            self.company_name,
            self.languages,
            default_language=self.transcriber.language,
            language_mode=self.language_mode,
        )


class BolnaAgentCreateResult(BaseModel):
    agent_id: str
    state: str = "created"
    version_id: str | None = None
    model_config = ConfigDict(extra="ignore")


class BolnaAgentStoredState(BaseModel):
    agent_id: str
    agent_name: str
    company_name: str
    state: str
    version_id: str | None = None
    created_at: datetime
    llm_provider: str
    llm_model: str
    transcriber_provider: str
    transcriber_language: str
    language_mode: str = "multilingual"
    languages: list[str] = Field(default_factory=lambda: ["en", "hi"])
    synthesizer_provider: str
    telephony_provider: str
    call_summary_enabled: bool
    selected_phone_number: str | None = None
    selected_phone_number_id: str | None = None
    selected_phone_telephony_provider: str | None = None


def build_bolna_agent_payload(config: BolnaAgentCreateConfig) -> dict[str, Any]:
    """Build the official Bolna POST /v2/agent request payload."""
    synthesizer_provider_config: dict[str, Any] = {
        "voice": config.synthesizer.voice,
        "model": config.synthesizer.model,
    }
    if config.synthesizer.voice_id:
        synthesizer_provider_config["voice_id"] = config.synthesizer.voice_id

    agent_config: dict[str, Any] = {
        "agent_name": config.agent_name,
        "agent_welcome_message": config.resolved_welcome_message(),
        "agent_type": "other",
        "call_summary_enabled": config.call_summary_enabled,
        "tasks": [
            {
                "task_type": "conversation",
                "tools_config": {
                    "input": {
                        "provider": config.telephony.provider,
                        "format": config.telephony.format,
                    },
                    "output": {
                        "provider": config.telephony.provider,
                        "format": config.telephony.format,
                    },
                    "transcriber": {
                        "provider": config.transcriber.provider,
                        "model": config.transcriber.model,
                        "language": config.transcriber.language,
                        "stream": config.transcriber.stream,
                        "encoding": config.transcriber.encoding,
                    },
                    "llm_agent": {
                        "agent_type": "simple_llm_agent",
                        "agent_flow_type": "streaming",
                        "llm_config": {
                            "provider": config.llm.provider,
                            "model": config.llm.model,
                            "temperature": config.llm.temperature,
                            "max_tokens": config.llm.max_tokens,
                        },
                    },
                    "synthesizer": {
                        "provider": config.synthesizer.provider,
                        "stream": config.synthesizer.stream,
                        "audio_format": config.synthesizer.audio_format,
                        "buffer_size": config.synthesizer.buffer_size,
                        "provider_config": synthesizer_provider_config,
                    },
                },
                "toolchain": {
                    "execution": "parallel",
                    "pipelines": [["transcriber", "llm", "synthesizer"]],
                },
                "task_config": {
                    "hangup_after_silence": config.task_behavior.hangup_after_silence,
                    "hangup_after_LLMCall": config.task_behavior.hangup_after_llm_call,
                    "incremental_delay": config.task_behavior.incremental_delay,
                    "number_of_words_for_interruption": config.task_behavior.number_of_words_for_interruption,
                    "call_terminate": config.task_behavior.call_terminate,
                    "backchanneling": config.task_behavior.backchanneling,
                    "check_if_user_online": config.task_behavior.check_if_user_online,
                    "trigger_user_online_message_after": config.task_behavior.trigger_user_online_message_after,
                    "voicemail": config.task_behavior.voicemail,
                },
            }
        ],
    }
    if config.webhook_url:
        agent_config["webhook_url"] = config.webhook_url

    return {
        "agent_config": agent_config,
        "agent_prompts": {
            "task_1": {
                "system_prompt": config.resolved_system_prompt(),
            }
        },
    }


class BolnaAgentClient:
    """Offline-testable client for Bolna Developer API v2 agent creation/retrieval."""

    def __init__(
        self,
        *,
        api_key: SecretStr,
        timeout_seconds: float = 10.0,
        client: httpx.Client | None = None,
    ) -> None:
        if not api_key.get_secret_value().strip():
            raise BolnaAgentCredentialsMissing("BOLNA_API_KEY is required.")
        self._api_key = api_key
        self._client = client or httpx.Client(timeout=timeout_seconds)
        self._owns_client = client is None

    @classmethod
    def from_settings(
        cls, settings: BolnaSettings, *, client: httpx.Client | None = None
    ) -> "BolnaAgentClient":
        if settings.bolna_api_key is None:
            raise BolnaAgentCredentialsMissing("BOLNA_API_KEY must be configured in the backend environment.")
        return cls(
            api_key=settings.bolna_api_key,
            timeout_seconds=settings.bolna_timeout_seconds,
            client=client,
        )

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._api_key.get_secret_value()}",
            "Content-Type": "application/json",
        }

    def create_agent(self, config: BolnaAgentCreateConfig) -> BolnaAgentCreateResult:
        payload = build_bolna_agent_payload(config)
        try:
            response = self._client.post(BOLNA_AGENT_CREATE_URL, json=payload, headers=self._headers())
        except httpx.RequestError:
            raise BolnaAgentAPIError("Bolna agent creation request failed due to a network or timeout error.") from None

        if response.status_code in {401, 403}:
            raise BolnaAgentAPIError("Bolna authentication failed; check BOLNA_API_KEY.", status_code=502)
        if response.status_code in {400, 422}:
            detail = self._extract_error_detail(response)
            logger.warning("Bolna agent creation rejected (HTTP %s): %s", response.status_code, detail)
            message = f"Bolna rejected the agent configuration (HTTP {response.status_code})"
            if detail:
                message = f"{message}: {detail}"
            raise BolnaAgentAPIError(message, status_code=422)
        if not 200 <= response.status_code < 300:
            detail = self._extract_error_detail(response)
            logger.warning("Bolna agent creation failed (HTTP %s): %s", response.status_code, detail)
            raise BolnaAgentAPIError(
                f"Bolna agent creation returned HTTP {response.status_code}" + (f": {detail}" if detail else "."),
                status_code=502,
            )
        try:
            body = response.json()
            if not isinstance(body, dict):
                raise ValueError
            result = BolnaAgentCreateResult.model_validate(body)
            if not result.agent_id.strip():
                raise ValueError
            return result
        except Exception:
            raise BolnaAgentAPIError("Bolna returned an unreadable agent creation response.") from None

    def _extract_error_detail(self, response: httpx.Response) -> str | None:
        secret = self._api_key.get_secret_value()
        raw_detail: str | None = None
        try:
            body = response.json()
            if isinstance(body, dict):
                for key in ("detail", "message", "error", "errors"):
                    if key in body and body[key] is not None:
                        val = body[key]
                        raw_detail = val if isinstance(val, str) else json.dumps(val, ensure_ascii=False)
                        break
                if raw_detail is None:
                    raw_detail = json.dumps(body, ensure_ascii=False)
            elif body is not None:
                raw_detail = str(body)
        except (ValueError, TypeError):
            text = (response.text or "").strip()
            if text:
                raw_detail = text
        if not raw_detail:
            return None
        sanitized = raw_detail.replace(secret, "[REDACTED]") if secret else raw_detail
        return sanitized[:500]

    def list_voices(self) -> list[BolnaVoiceProfile]:
        """Discover available voice profiles from Bolna's account voice endpoints."""
        voices: list[BolnaVoiceProfile] = []
        seen_ids: set[str] = set()

        for url, source in ((BOLNA_ME_VOICES_URL, "account"), (BOLNA_CUSTOM_TTS_URL, "custom")):
            try:
                response = self._client.get(url, headers=self._headers())
            except httpx.RequestError:
                if source == "account":
                    raise BolnaAgentAPIError(
                        "Failed to retrieve Bolna voice profiles due to a network or timeout error."
                    ) from None
                continue

            if response.status_code in {401, 403}:
                raise BolnaAgentAPIError("Bolna authentication failed; check BOLNA_API_KEY.", status_code=502)
            if source == "custom" and response.status_code == 404:
                continue
            if not 200 <= response.status_code < 300:
                if source == "account":
                    detail = self._extract_error_detail(response)
                    raise BolnaAgentAPIError(
                        f"Bolna voice discovery returned HTTP {response.status_code}"
                        + (f": {detail}" if detail else "."),
                        status_code=502,
                    )
                continue

            try:
                body = response.json()
            except (ValueError, TypeError):
                if source == "account":
                    raise BolnaAgentAPIError("Bolna returned an unreadable voice list response.") from None
                continue

            items = (
                body
                if isinstance(body, list)
                else body.get("voices") or body.get("data") or []
                if isinstance(body, dict)
                else []
            )
            for item in items:
                if not isinstance(item, dict):
                    continue
                voice_id = str(item.get("voice_id") or item.get("id") or "").strip()
                name = str(item.get("name") or item.get("voice_name") or item.get("custom_tts_voice") or voice_id).strip()
                provider = str(item.get("provider") or ("custom" if source == "custom" else "")).strip()
                if not voice_id or not provider or voice_id in seen_ids:
                    continue
                seen_ids.add(voice_id)
                voices.append(
                    BolnaVoiceProfile(
                        voice_id=voice_id,
                        name=name,
                        provider=provider,
                        model=str(item["model"]).strip() if item.get("model") else None,
                        language=str(item["language"]).strip() if item.get("language") else None,
                        accent=str(item["accent"]).strip() if item.get("accent") else None,
                        source=source,
                    )
                )
        return voices

    def list_providers(self) -> list[BolnaAccountProvider]:
        """Retrieve connected provider keys from GET /providers."""
        try:
            response = self._client.get(BOLNA_PROVIDERS_URL, headers=self._headers())
        except httpx.RequestError:
            raise BolnaAgentAPIError(
                "Failed to retrieve Bolna account providers due to a network or timeout error."
            ) from None
        if response.status_code in {401, 403}:
            raise BolnaAgentAPIError("Bolna authentication failed; check BOLNA_API_KEY.", status_code=502)
        if not 200 <= response.status_code < 300:
            detail = self._extract_error_detail(response)
            raise BolnaAgentAPIError(
                f"Bolna provider discovery returned HTTP {response.status_code}"
                + (f": {detail}" if detail else "."),
                status_code=502,
            )
        try:
            body = response.json()
        except (ValueError, TypeError):
            raise BolnaAgentAPIError("Bolna returned an unreadable provider list response.") from None

        items = (
            body
            if isinstance(body, list)
            else body.get("providers") or body.get("data") or []
            if isinstance(body, dict)
            else []
        )
        results: list[BolnaAccountProvider] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            provider_name = str(item.get("provider_name") or item.get("name") or "").strip()
            if not provider_name:
                continue
            inferred = provider_name.split("_")[0].lower() if "_" in provider_name else provider_name.lower()
            results.append(
                BolnaAccountProvider(
                    provider_id=str(item["provider_id"]).strip() if item.get("provider_id") else None,
                    provider_name=provider_name,
                    inferred_provider=inferred or None,
                )
            )
        return results

    def list_phone_numbers(self) -> list[BolnaAccountPhoneNumber]:
        """Retrieve account phone numbers and their telephony providers from GET /phone-numbers/all."""
        try:
            response = self._client.get(BOLNA_PHONE_NUMBERS_URL, headers=self._headers())
        except httpx.RequestError:
            raise BolnaAgentAPIError(
                "Failed to retrieve Bolna phone numbers due to a network or timeout error."
            ) from None
        if response.status_code in {401, 403}:
            raise BolnaAgentAPIError("Bolna authentication failed; check BOLNA_API_KEY.", status_code=502)
        if not 200 <= response.status_code < 300:
            detail = self._extract_error_detail(response)
            raise BolnaAgentAPIError(
                f"Bolna phone-number discovery returned HTTP {response.status_code}"
                + (f": {detail}" if detail else "."),
                status_code=502,
            )
        try:
            body = response.json()
        except (ValueError, TypeError):
            raise BolnaAgentAPIError("Bolna returned an unreadable phone-number list response.") from None

        items = (
            body
            if isinstance(body, list)
            else body.get("phone_numbers") or body.get("data") or []
            if isinstance(body, dict)
            else []
        )
        numbers: list[BolnaAccountPhoneNumber] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            phone = str(item.get("phone_number") or item.get("number") or "").strip()
            telephony = str(item.get("telephony_provider") or item.get("provider") or "").strip()
            if not phone or not telephony:
                continue
            numbers.append(
                BolnaAccountPhoneNumber(
                    id=str(item["id"]).strip() if item.get("id") else None,
                    phone_number=phone,
                    telephony_provider=telephony,
                    agent_id=str(item["agent_id"]).strip() if item.get("agent_id") else None,
                    rented=bool(item["rented"]) if isinstance(item.get("rented"), bool) else None,
                    price=str(item["price"]).strip() if item.get("price") is not None else None,
                    renewal_at=str(item["renewal_at"]).strip() if item.get("renewal_at") else None,
                )
            )
        return numbers

    def discover_account_options(self) -> BolnaDiscoveryRead:
        """Discover voices, connected providers, and telephony phone numbers from Bolna."""
        errors: dict[str, str] = {}
        voices: list[BolnaVoiceProfile] = []
        providers: list[BolnaAccountProvider] = []
        numbers: list[BolnaAccountPhoneNumber] = []

        try:
            voices = self.list_voices()
        except BolnaAgentAPIError as exc:
            errors["voices"] = str(exc)

        try:
            providers = self.list_providers()
        except BolnaAgentAPIError as exc:
            errors["providers"] = str(exc)

        try:
            numbers = self.list_phone_numbers()
        except BolnaAgentAPIError as exc:
            errors["phone_numbers"] = str(exc)

        telephony_providers = sorted({item.telephony_provider for item in numbers if item.telephony_provider})
        return BolnaDiscoveryRead(
            voices=voices,
            account_providers=providers,
            phone_numbers=numbers,
            telephony_providers=telephony_providers,
            errors=errors,
        )

    def get_agent(self, agent_id: str) -> dict[str, Any]:
        cleaned = agent_id.strip()
        if not cleaned or not _UUID_RE.fullmatch(cleaned):
            raise BolnaAgentAPIError("Invalid Bolna agent ID.", status_code=422)
        url = BOLNA_AGENT_GET_URL.format(cleaned)
        try:
            response = self._client.get(url, headers=self._headers())
        except httpx.RequestError:
            raise BolnaAgentAPIError("Bolna agent retrieval failed due to a network or timeout error.") from None
        if response.status_code in {401, 403}:
            raise BolnaAgentAPIError("Bolna authentication failed; check BOLNA_API_KEY.", status_code=502)
        if response.status_code == 404:
            raise BolnaAgentAPIError("Bolna agent was not found.", status_code=404)
        if not 200 <= response.status_code < 300:
            raise BolnaAgentAPIError(f"Bolna agent retrieval returned HTTP {response.status_code}.", status_code=502)
        try:
            body = response.json()
            if not isinstance(body, dict):
                raise ValueError
            return body
        except ValueError:
            raise BolnaAgentAPIError("Bolna returned an unreadable agent retrieval response.") from None


class BolnaAgentRegistryState(BaseModel):
    active_agent_id: str | None = None
    agents: list[BolnaAgentStoredState] = Field(default_factory=list)
    selected_phone_number: str | None = None
    selected_phone_number_id: str | None = None
    selected_phone_telephony_provider: str | None = None


class BolnaAgentStateStore:
    """Stores non-secret metadata for programmatically created Bolna agents and active selection."""

    def __init__(self, path: Path = DEFAULT_AGENT_STATE_PATH) -> None:
        self.path = path

    def load_registry(self) -> BolnaAgentRegistryState:
        if not self.path.exists():
            return BolnaAgentRegistryState()
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and "agents" in raw:
                return BolnaAgentRegistryState.model_validate(raw)
            # Backward compatibility: migrate legacy single-agent state file in memory
            legacy = BolnaAgentStoredState.model_validate(raw)
            return BolnaAgentRegistryState(
                active_agent_id=legacy.agent_id,
                agents=[legacy],
                selected_phone_number=legacy.selected_phone_number,
                selected_phone_number_id=legacy.selected_phone_number_id,
                selected_phone_telephony_provider=legacy.selected_phone_telephony_provider,
            )
        except Exception:
            return BolnaAgentRegistryState()

    def _write_registry(self, registry: BolnaAgentRegistryState) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(registry.model_dump_json(indent=2), encoding="utf-8")

    def list_agents(self) -> list[BolnaAgentStoredState]:
        return self.load_registry().agents

    def get_active_agent_id(self) -> str | None:
        return self.load_registry().active_agent_id

    def get_selected_phone_number(self) -> tuple[str | None, str | None]:
        registry = self.load_registry()
        active = self.load()
        if active and active.selected_phone_number:
            return active.selected_phone_number, active.selected_phone_telephony_provider
        return registry.selected_phone_number, registry.selected_phone_telephony_provider

    def load(self) -> BolnaAgentStoredState | None:
        registry = self.load_registry()
        if not registry.agents:
            return None
        if registry.active_agent_id:
            for item in registry.agents:
                if item.agent_id == registry.active_agent_id:
                    return item
        return registry.agents[-1]

    def save(self, config: BolnaAgentCreateConfig, result: BolnaAgentCreateResult) -> BolnaAgentStoredState:
        registry = self.load_registry()
        stored = BolnaAgentStoredState(
            agent_id=result.agent_id,
            agent_name=config.agent_name,
            company_name=config.company_name,
            state=result.state,
            version_id=result.version_id,
            created_at=datetime.now(timezone.utc),
            llm_provider=config.llm.provider,
            llm_model=config.llm.model,
            transcriber_provider=config.transcriber.provider,
            transcriber_language=config.transcriber.language,
            language_mode=config.language_mode,
            languages=config.languages,
            synthesizer_provider=config.synthesizer.provider,
            telephony_provider=config.telephony.provider,
            call_summary_enabled=config.call_summary_enabled,
        )
        agents = [item for item in registry.agents if item.agent_id != stored.agent_id]
        agents.append(stored)
        registry.agents = agents
        registry.active_agent_id = stored.agent_id
        self._write_registry(registry)
        return stored

    def set_active_agent(self, agent_id: str) -> BolnaAgentRegistryState:
        registry = self.load_registry()
        registry.active_agent_id = agent_id
        self._write_registry(registry)
        return registry

    def sync_from_remote(self, agent_id: str, remote: dict[str, Any]) -> BolnaAgentStoredState | None:
        """Update stored non-secret metadata for an agent from GET /v2/agent/{agent_id}."""
        summary = extract_remote_agent_summary(remote)
        registry = self.load_registry()
        updated_item: BolnaAgentStoredState | None = None
        new_agents: list[BolnaAgentStoredState] = []
        for item in registry.agents:
            if item.agent_id == agent_id:
                updates = {k: v for k, v in summary.items() if v is not None}
                updated_item = item.model_copy(update=updates)
                new_agents.append(updated_item)
            else:
                new_agents.append(item)
        if updated_item is None:
            return None
        registry.agents = new_agents
        self._write_registry(registry)
        return updated_item

    def update_selected_phone_number(self, number: BolnaAccountPhoneNumber) -> BolnaAgentStoredState | None:
        registry = self.load_registry()
        registry.selected_phone_number = number.phone_number
        registry.selected_phone_number_id = number.id
        registry.selected_phone_telephony_provider = number.telephony_provider
        updated_active: BolnaAgentStoredState | None = None
        new_agents: list[BolnaAgentStoredState] = []
        for item in registry.agents:
            if item.agent_id == registry.active_agent_id:
                updated_active = item.model_copy(
                    update={
                        "selected_phone_number": number.phone_number,
                        "selected_phone_number_id": number.id,
                        "selected_phone_telephony_provider": number.telephony_provider,
                    }
                )
                new_agents.append(updated_active)
            else:
                new_agents.append(item)
        registry.agents = new_agents
        self._write_registry(registry)
        return updated_active


def extract_remote_agent_summary(remote: dict[str, Any]) -> dict[str, Any]:
    """Safely extract non-secret provider/model metadata from Bolna GET /v2/agent/{agent_id}."""
    agent_cfg = remote.get("agent_config") if isinstance(remote.get("agent_config"), dict) else remote
    if not isinstance(agent_cfg, dict):
        return {}
    tasks = agent_cfg.get("tasks") if isinstance(agent_cfg.get("tasks"), list) else []
    first_task = tasks[0] if tasks and isinstance(tasks[0], dict) else {}
    tools = first_task.get("tools_config") if isinstance(first_task.get("tools_config"), dict) else {}

    llm_cfg = (
        tools.get("llm_agent", {}).get("llm_config", {})
        if isinstance(tools.get("llm_agent"), dict)
        else {}
    )
    stt_cfg = tools.get("transcriber") if isinstance(tools.get("transcriber"), dict) else {}
    tts_cfg = tools.get("synthesizer") if isinstance(tools.get("synthesizer"), dict) else {}
    input_cfg = tools.get("input") if isinstance(tools.get("input"), dict) else {}

    return {
        "agent_name": str(agent_cfg["agent_name"]).strip() if agent_cfg.get("agent_name") else None,
        "state": str(remote.get("state") or remote.get("status")).strip()
        if (remote.get("state") or remote.get("status"))
        else None,
        "llm_provider": str(llm_cfg["provider"]).strip() if llm_cfg.get("provider") else None,
        "llm_model": str(llm_cfg["model"]).strip() if llm_cfg.get("model") else None,
        "transcriber_provider": str(stt_cfg["provider"]).strip() if stt_cfg.get("provider") else None,
        "transcriber_language": str(stt_cfg["language"]).strip() if stt_cfg.get("language") else None,
        "synthesizer_provider": str(tts_cfg["provider"]).strip() if tts_cfg.get("provider") else None,
        "telephony_provider": str(input_cfg["provider"]).strip() if input_cfg.get("provider") else None,
    }


def resolve_bolna_agent_id(settings: BolnaSettings, store: BolnaAgentStateStore | None = None) -> str | None:
    """Resolve active Bolna agent ID: UI/store selection first, env variable as fallback."""
    active_store = store or BolnaAgentStateStore()
    selected_id = active_store.get_active_agent_id()
    if selected_id:
        return selected_id
    return settings.bolna_agent_id


def resolve_from_phone_number(settings: BolnaSettings, store: BolnaAgentStateStore | None = None) -> str | None:
    """Resolve outbound caller ID: UI/store selection first, env variable as fallback."""
    active_store = store or BolnaAgentStateStore()
    selected_number, _ = active_store.get_selected_phone_number()
    if selected_number:
        return selected_number
    return settings.bolna_from_phone_number
