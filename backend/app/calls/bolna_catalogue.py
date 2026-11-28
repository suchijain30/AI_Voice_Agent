"""Centralized, documentation-verified Bolna configuration catalogue and compatibility rules."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

CostTier = Literal["budget", "balanced", "premium"]

TIER_DESCRIPTIONS: dict[CostTier, dict[str, str]] = {
    "budget": {
        "label": "Budget",
        "description": "Lowest cost for straightforward screening conversations.",
    },
    "balanced": {
        "label": "Balanced — Recommended",
        "description": "Best balance of conversation quality, speed, and cost for our recruitment POC.",
    },
    "premium": {
        "label": "Premium",
        "description": "Higher capability for complex conversations, potentially higher cost.",
    },
}

VERIFICATION_DATE = "2026-11-28"


class CatalogueModelOption(BaseModel):
    api_value: str
    display_name: str
    provider: str
    cost_tier: CostTier
    tier_label: str
    tier_description: str
    pricing_note: str = "Pricing not verified"
    capability_note: str
    supported_languages: list[str] = Field(default_factory=list)
    supports_code_switching: bool = False
    source: str
    verified_date: str = VERIFICATION_DATE


class CatalogueProviderOption(BaseModel):
    api_value: str
    display_name: str
    category: Literal["llm", "transcriber", "telephony", "synthesizer"]
    compatibility_note: str
    requires_account_integration: bool = True
    models: list[CatalogueModelOption] = Field(default_factory=list)
    source: str
    verified_date: str = VERIFICATION_DATE


LLM_CATALOGUE: list[CatalogueProviderOption] = [
    CatalogueProviderOption(
        api_value="openai",
        display_name="OpenAI",
        category="llm",
        compatibility_note="Native Bolna LLM integration; uses Bolna bundled credits or OPENAI_API_KEY.",
        source="https://docs.bolna.ai (LLM configuration)",
        models=[
            CatalogueModelOption(
                api_value="gpt-4o-mini",
                display_name="GPT-4o Mini",
                provider="openai",
                cost_tier="balanced",
                tier_label=TIER_DESCRIPTIONS["balanced"]["label"],
                tier_description=TIER_DESCRIPTIONS["balanced"]["description"],
                pricing_note="Pricing not verified (Bolna bundled PAYG starts at $0.06/min per Phase 2 snapshot)",
                capability_note="Fast, reliable instruction following for structured HR screening.",
                supported_languages=["en", "en-IN", "hi", "ta", "te", "mr", "bn", "fr", "es"],
                supports_code_switching=True,
                source="https://docs.bolna.ai (LLM configuration)",
            ),
            CatalogueModelOption(
                api_value="gpt-4o",
                display_name="GPT-4o",
                provider="openai",
                cost_tier="premium",
                tier_label=TIER_DESCRIPTIONS["premium"]["label"],
                tier_description=TIER_DESCRIPTIONS["premium"]["description"],
                pricing_note="Pricing not verified",
                capability_note="Higher reasoning capability for nuanced multi-turn candidate questions.",
                supported_languages=["en", "en-IN", "hi", "ta", "te", "mr", "bn", "fr", "es"],
                supports_code_switching=True,
                source="https://docs.bolna.ai (LLM configuration)",
            ),
            CatalogueModelOption(
                api_value="gpt-4.1-mini",
                display_name="GPT-4.1 Mini",
                provider="openai",
                cost_tier="balanced",
                tier_label=TIER_DESCRIPTIONS["balanced"]["label"],
                tier_description=TIER_DESCRIPTIONS["balanced"]["description"],
                pricing_note="Pricing not verified",
                capability_note="Balanced latency and instruction adherence.",
                supported_languages=["en", "en-IN", "hi", "ta", "te", "mr", "bn", "fr", "es"],
                supports_code_switching=True,
                source="https://docs.bolna.ai (LLM configuration)",
            ),
        ],
    ),
    CatalogueProviderOption(
        api_value="anthropic",
        display_name="Anthropic (Claude)",
        category="llm",
        compatibility_note="Native Bolna LLM integration; may require ANTHROPIC_API_KEY in Bolna.",
        source="https://docs.bolna.ai (LLM configuration)",
        models=[
            CatalogueModelOption(
                api_value="claude-haiku-4-5",
                display_name="Claude Haiku 4.5",
                provider="anthropic",
                cost_tier="budget",
                tier_label=TIER_DESCRIPTIONS["budget"]["label"],
                tier_description=TIER_DESCRIPTIONS["budget"]["description"],
                pricing_note="Pricing not verified",
                capability_note="Low-latency conversational screening.",
                supported_languages=["en", "en-IN", "hi", "fr", "es"],
                supports_code_switching=True,
                source="https://docs.bolna.ai (LLM configuration)",
            ),
            CatalogueModelOption(
                api_value="claude-sonnet-5",
                display_name="Claude Sonnet 5",
                provider="anthropic",
                cost_tier="premium",
                tier_label=TIER_DESCRIPTIONS["premium"]["label"],
                tier_description=TIER_DESCRIPTIONS["premium"]["description"],
                pricing_note="Pricing not verified",
                capability_note="Strong conversational nuance and guardrail adherence.",
                supported_languages=["en", "en-IN", "hi", "fr", "es"],
                supports_code_switching=True,
                source="https://docs.bolna.ai (LLM configuration)",
            ),
        ],
    ),
    CatalogueProviderOption(
        api_value="gemini",
        display_name="Google Gemini",
        category="llm",
        compatibility_note="Native Bolna LLM integration.",
        source="https://docs.bolna.ai (LLM configuration)",
        models=[
            CatalogueModelOption(
                api_value="gemini-2.5-flash",
                display_name="Gemini 2.5 Flash",
                provider="gemini",
                cost_tier="budget",
                tier_label=TIER_DESCRIPTIONS["budget"]["label"],
                tier_description=TIER_DESCRIPTIONS["budget"]["description"],
                pricing_note="Pricing not verified",
                capability_note="Fast multilingual streaming inference.",
                supported_languages=["en", "en-IN", "hi", "ta", "te", "mr", "bn", "fr", "es"],
                supports_code_switching=True,
                source="https://docs.bolna.ai (LLM configuration)",
            ),
            CatalogueModelOption(
                api_value="gemini-2.5-pro",
                display_name="Gemini 2.5 Pro",
                provider="gemini",
                cost_tier="premium",
                tier_label=TIER_DESCRIPTIONS["premium"]["label"],
                tier_description=TIER_DESCRIPTIONS["premium"]["description"],
                pricing_note="Pricing not verified",
                capability_note="Higher capability for complex reasoning.",
                supported_languages=["en", "en-IN", "hi", "ta", "te", "mr", "bn", "fr", "es"],
                supports_code_switching=True,
                source="https://docs.bolna.ai (LLM configuration)",
            ),
        ],
    ),
    CatalogueProviderOption(
        api_value="azure-openai",
        display_name="Azure OpenAI",
        category="llm",
        compatibility_note="Requires Azure OpenAI credentials configured in Bolna.",
        source="https://docs.bolna.ai (LLM configuration)",
        models=[
            CatalogueModelOption(
                api_value="gpt-4o-mini",
                display_name="Azure GPT-4o Mini",
                provider="azure-openai",
                cost_tier="balanced",
                tier_label=TIER_DESCRIPTIONS["balanced"]["label"],
                tier_description=TIER_DESCRIPTIONS["balanced"]["description"],
                pricing_note="Pricing not verified",
                capability_note="Enterprise regional deployment via Azure.",
                supported_languages=["en", "en-IN", "hi", "fr", "es"],
                supports_code_switching=True,
                source="https://docs.bolna.ai (LLM configuration)",
            ),
            CatalogueModelOption(
                api_value="gpt-4.1",
                display_name="Azure GPT-4.1",
                provider="azure-openai",
                cost_tier="premium",
                tier_label=TIER_DESCRIPTIONS["premium"]["label"],
                tier_description=TIER_DESCRIPTIONS["premium"]["description"],
                pricing_note="Pricing not verified",
                capability_note="Enterprise high-capability model.",
                supported_languages=["en", "en-IN", "hi", "fr", "es"],
                supports_code_switching=True,
                source="https://docs.bolna.ai (LLM configuration)",
            ),
        ],
    ),
]

_INDIAN_AND_EN = ["en", "en-IN", "hi", "bn", "gu", "kn", "ml", "mr", "od", "pa", "ta", "te", "ur"]
_ALL_DOC_LANGUAGES = [
    "en", "en-IN", "hi", "bn", "as", "gu", "kn", "ml", "mr", "od", "pa", "ta", "te", "ur",
    "fr", "es", "id", "ms", "nl", "zh",
]

TRANSCRIBER_CATALOGUE: list[CatalogueProviderOption] = [
    CatalogueProviderOption(
        api_value="deepgram",
        display_name="Deepgram",
        category="transcriber",
        compatibility_note="Use nova-2 for multilingual/Indian languages; nova-3 is English-optimized.",
        source="https://docs.bolna.ai (Deepgram transcriber)",
        models=[
            CatalogueModelOption(
                api_value="nova-2",
                display_name="Deepgram Nova-2",
                provider="deepgram",
                cost_tier="balanced",
                tier_label=TIER_DESCRIPTIONS["balanced"]["label"],
                tier_description=TIER_DESCRIPTIONS["balanced"]["description"],
                pricing_note="Pricing not verified",
                capability_note="Broad multilingual coverage (30+ languages); single startup language per call.",
                supported_languages=_ALL_DOC_LANGUAGES,
                supports_code_switching=False,
                source="https://docs.bolna.ai (Deepgram transcriber)",
            ),
            CatalogueModelOption(
                api_value="nova-2-phonecall",
                display_name="Deepgram Nova-2 Phonecall",
                provider="deepgram",
                cost_tier="balanced",
                tier_label=TIER_DESCRIPTIONS["balanced"]["label"],
                tier_description=TIER_DESCRIPTIONS["balanced"]["description"],
                pricing_note="Pricing not verified",
                capability_note="Tuned for 8kHz telephony audio.",
                supported_languages=["en", "en-IN", "hi", "es", "fr"],
                supports_code_switching=False,
                source="https://docs.bolna.ai (Deepgram transcriber)",
            ),
            CatalogueModelOption(
                api_value="nova-3",
                display_name="Deepgram Nova-3 (English)",
                provider="deepgram",
                cost_tier="premium",
                tier_label=TIER_DESCRIPTIONS["premium"]["label"],
                tier_description=TIER_DESCRIPTIONS["premium"]["description"],
                pricing_note="Pricing not verified",
                capability_note="Lowest-latency English transcription; not recommended for non-English.",
                supported_languages=["en", "en-IN"],
                supports_code_switching=False,
                source="https://docs.bolna.ai (Deepgram transcriber)",
            ),
        ],
    ),
    CatalogueProviderOption(
        api_value="sarvam",
        display_name="Sarvam AI",
        category="transcriber",
        compatibility_note="Speech-to-text only (not a telephony provider). Optimized for Indian languages and Hinglish.",
        source="https://docs.bolna.ai (Sarvam transcriber)",
        models=[
            CatalogueModelOption(
                api_value="saaras:v4",
                display_name="Sarvam Saaras v4",
                provider="sarvam",
                cost_tier="balanced",
                tier_label=TIER_DESCRIPTIONS["balanced"]["label"],
                tier_description=TIER_DESCRIPTIONS["balanced"]["description"],
                pricing_note="Pricing not verified",
                capability_note="Supports Indian languages and Hindi-English code-switching (Hinglish).",
                supported_languages=_INDIAN_AND_EN,
                supports_code_switching=True,
                source="https://docs.bolna.ai (Sarvam transcriber)",
            ),
            CatalogueModelOption(
                api_value="saaras:v3",
                display_name="Sarvam Saaras v3",
                provider="sarvam",
                cost_tier="budget",
                tier_label=TIER_DESCRIPTIONS["budget"]["label"],
                tier_description=TIER_DESCRIPTIONS["budget"]["description"],
                pricing_note="Pricing not verified",
                capability_note="Indian language recognition and code-switching.",
                supported_languages=_INDIAN_AND_EN,
                supports_code_switching=True,
                source="https://docs.bolna.ai (Sarvam transcriber)",
            ),
        ],
    ),
    CatalogueProviderOption(
        api_value="soniox",
        display_name="Soniox",
        category="transcriber",
        compatibility_note="Real-time multilingual & mid-sentence code-switching STT.",
        source="https://docs.bolna.ai (Soniox transcriber)",
        models=[
            CatalogueModelOption(
                api_value="stt-rt-v6",
                display_name="Soniox Real-Time v6",
                provider="soniox",
                cost_tier="premium",
                tier_label=TIER_DESCRIPTIONS["premium"]["label"],
                tier_description=TIER_DESCRIPTIONS["premium"]["description"],
                pricing_note="Pricing not verified",
                capability_note="Multilingual auto-detection and seamless Hinglish code-switching.",
                supported_languages=_ALL_DOC_LANGUAGES,
                supports_code_switching=True,
                source="https://docs.bolna.ai (Soniox transcriber)",
            ),
            CatalogueModelOption(
                api_value="stt-rt-v5",
                display_name="Soniox Real-Time v5",
                provider="soniox",
                cost_tier="balanced",
                tier_label=TIER_DESCRIPTIONS["balanced"]["label"],
                tier_description=TIER_DESCRIPTIONS["balanced"]["description"],
                pricing_note="Pricing not verified",
                capability_note="Multilingual streaming with code-switching support.",
                supported_languages=_ALL_DOC_LANGUAGES,
                supports_code_switching=True,
                source="https://docs.bolna.ai (Soniox transcriber)",
            ),
        ],
    ),
    CatalogueProviderOption(
        api_value="gemini",
        display_name="Google Gemini Transcribe",
        category="transcriber",
        compatibility_note="Multilingual streaming STT supporting mixed vocabulary.",
        source="https://docs.bolna.ai (Gemini transcriber)",
        models=[
            CatalogueModelOption(
                api_value="gemini-3.5-transcribe-live",
                display_name="Gemini 3.5 Transcribe Live",
                provider="gemini",
                cost_tier="balanced",
                tier_label=TIER_DESCRIPTIONS["balanced"]["label"],
                tier_description=TIER_DESCRIPTIONS["balanced"]["description"],
                pricing_note="Pricing not verified",
                capability_note="Multilingual streaming with mixed-language vocabulary support.",
                supported_languages=_ALL_DOC_LANGUAGES,
                supports_code_switching=True,
                source="https://docs.bolna.ai (Gemini transcriber)",
            ),
        ],
    ),
]

TELEPHONY_CATALOGUE: list[CatalogueProviderOption] = [
    CatalogueProviderOption(
        api_value="plivo",
        display_name="Plivo",
        category="telephony",
        compatibility_note="India & global outbound/inbound telephony; requires Plivo integration/number in Bolna.",
        source="https://docs.bolna.ai (Telephony)",
    ),
    CatalogueProviderOption(
        api_value="twilio",
        display_name="Twilio",
        category="telephony",
        compatibility_note="Best suited for international calls outside India; requires Twilio integration/number in Bolna.",
        source="https://docs.bolna.ai (Telephony)",
    ),
    CatalogueProviderOption(
        api_value="exotel",
        display_name="Exotel",
        category="telephony",
        compatibility_note="India cloud telephony (ExoPhones); requires Exotel integration in Bolna.",
        source="https://docs.bolna.ai (Telephony)",
    ),
    CatalogueProviderOption(
        api_value="vobiz",
        display_name="Vobiz",
        category="telephony",
        compatibility_note="India telephony provider; requires Vobiz configuration in Bolna.",
        source="https://docs.bolna.ai (Telephony)",
    ),
    CatalogueProviderOption(
        api_value="sip",
        display_name="Custom SIP / BYOT",
        category="telephony",
        compatibility_note="Bring your own SIP trunk (Airtel, Acefone, Telnyx, etc.) configured in Bolna.",
        source="https://docs.bolna.ai (Telephony)",
    ),
]


class BolnaCatalogueRead(BaseModel):
    llm_providers: list[CatalogueProviderOption]
    transcriber_providers: list[CatalogueProviderOption]
    telephony_providers: list[CatalogueProviderOption]
    tiers: dict[CostTier, dict[str, str]]
    verification_date: str = VERIFICATION_DATE


def get_bolna_catalogue() -> BolnaCatalogueRead:
    return BolnaCatalogueRead(
        llm_providers=LLM_CATALOGUE,
        transcriber_providers=TRANSCRIBER_CATALOGUE,
        telephony_providers=TELEPHONY_CATALOGUE,
        tiers=TIER_DESCRIPTIONS,
    )


def validate_bolna_catalogue_compatibility(
    *,
    llm_provider: str,
    llm_model: str,
    transcriber_provider: str,
    transcriber_model: str,
    transcriber_language: str,
    telephony_provider: str,
    advanced_override: bool = False,
) -> list[str]:
    """Validate provider/model/telephony compatibility against verified Bolna catalogue.

    Returns a list of error strings (empty if valid).
    """
    errors: list[str] = []

    llm_providers_map = {p.api_value: p for p in LLM_CATALOGUE}
    transcriber_providers_map = {p.api_value: p for p in TRANSCRIBER_CATALOGUE}
    telephony_providers_map = {p.api_value: p for p in TELEPHONY_CATALOGUE}

    # Always block category confusion (e.g. STT or LLM provider used as telephony)
    non_telephony = set(llm_providers_map) | set(transcriber_providers_map) | {"elevenlabs", "polly", "cartesia"}
    if telephony_provider in non_telephony:
        errors.append(
            f"'{telephony_provider}' is not a Bolna telephony provider. "
            f"Valid telephony providers: {', '.join(sorted(telephony_providers_map))}."
        )
    elif not advanced_override and telephony_provider not in telephony_providers_map:
        errors.append(
            f"Unsupported telephony provider '{telephony_provider}'. "
            f"Supported options: {', '.join(sorted(telephony_providers_map))}."
        )

    if not advanced_override:
        llm_p = llm_providers_map.get(llm_provider)
        if llm_p is None:
            errors.append(
                f"Unsupported LLM provider '{llm_provider}'. "
                f"Supported providers: {', '.join(sorted(llm_providers_map))}."
            )
        else:
            valid_llm_models = {m.api_value for m in llm_p.models}
            if llm_model not in valid_llm_models:
                errors.append(
                    f"LLM model '{llm_model}' is not compatible with provider '{llm_provider}'. "
                    f"Valid models for {llm_provider}: {', '.join(sorted(valid_llm_models))}."
                )

        stt_p = transcriber_providers_map.get(transcriber_provider)
        if stt_p is None:
            errors.append(
                f"Unsupported transcriber provider '{transcriber_provider}'. "
                f"Supported providers: {', '.join(sorted(transcriber_providers_map))}."
            )
        else:
            models_by_id = {m.api_value: m for m in stt_p.models}
            stt_m = models_by_id.get(transcriber_model)
            if stt_m is None:
                errors.append(
                    f"Transcriber model '{transcriber_model}' is not compatible with provider '{transcriber_provider}'. "
                    f"Valid models for {transcriber_provider}: {', '.join(sorted(models_by_id))}."
                )
            elif stt_m.supported_languages and transcriber_language not in stt_m.supported_languages:
                errors.append(
                    f"Language '{transcriber_language}' is not verified for {transcriber_provider}/{transcriber_model}. "
                    f"Supported: {', '.join(stt_m.supported_languages)}."
                )

    return errors
