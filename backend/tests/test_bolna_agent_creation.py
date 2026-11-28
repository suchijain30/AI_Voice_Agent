import json
from uuid import uuid4

import httpx
import pytest
from pydantic import SecretStr, ValidationError

from app.calls.bolna_agent import (
    BolnaAgentAPIError,
    BolnaAgentClient,
    BolnaAgentCreateConfig,
    BolnaAgentCredentialsMissing,
    BolnaAgentStateStore,
    build_bolna_agent_payload,
)
from app.calls.bolna_routes import (
    get_bolna_agent_client,
    get_bolna_agent_state_store,
    get_optional_bolna_agent_client,
)
from app.config import BolnaSettings

AGENT_UUID = "11111111-2222-4333-8444-555555555555"


def _explicit_config(**overrides) -> BolnaAgentCreateConfig:
    base = {
        "agent_name": "HR Screening Agent",
        "company_name": "Acme Corp",
        "llm": {"provider": "openai", "model": "gpt-4o-mini"},
        "transcriber": {"provider": "deepgram", "model": "nova-2", "language": "en"},
        "synthesizer": {
            "provider": "polly",
            "model": "generative",
            "voice": "Kajal",
            "voice_id": None,
        },
        "telephony": {"provider": "plivo"},
    }
    base.update(overrides)
    return BolnaAgentCreateConfig(**base)


def test_bolna_agent_config_requires_explicit_provider_values_and_builds_payload():
    # No hardcoded provider defaults: omitting llm/transcriber/synthesizer/telephony fails validation
    with pytest.raises(ValidationError):
        BolnaAgentCreateConfig(agent_name="Missing Providers", company_name="Acme")

    config = _explicit_config(webhook_url="https://example.com/webhook")
    payload = build_bolna_agent_payload(config)

    assert payload["agent_config"]["agent_name"] == "HR Screening Agent"
    assert "Acme Corp" in payload["agent_config"]["agent_welcome_message"]
    assert "{candidate_name}" in payload["agent_config"]["agent_welcome_message"]
    assert payload["agent_config"]["webhook_url"] == "https://example.com/webhook"

    task = payload["agent_config"]["tasks"][0]
    assert task["tools_config"]["llm_agent"]["llm_config"]["model"] == "gpt-4o-mini"
    assert task["tools_config"]["transcriber"]["language"] == "en"
    assert task["tools_config"]["synthesizer"]["provider_config"] == {"voice": "Kajal", "model": "generative"}
    assert "voice_id" not in task["tools_config"]["synthesizer"]["provider_config"]
    assert task["tools_config"]["input"]["provider"] == "plivo"

    prompt = payload["agent_prompts"]["task_1"]["system_prompt"]
    assert "AI HR recruitment screening assistant" in prompt
    assert "{screening_questions}" in prompt
    assert "Hinglish" in prompt

    with pytest.raises(ValidationError):
        _explicit_config(webhook_url="ftp://invalid.example.com")


def test_bolna_agent_multilingual_and_language_validation():
    multilingual_cfg = _explicit_config(
        language_mode="multilingual",
        languages=["en", "ta", "te", "fr", "es"],
        transcriber={"provider": "deepgram", "model": "nova-2", "language": "ta"},
    )
    payload = build_bolna_agent_payload(multilingual_cfg)
    assert payload["agent_config"]["tasks"][0]["tools_config"]["transcriber"]["language"] == "ta"
    prompt = payload["agent_prompts"]["task_1"]["system_prompt"]
    assert "Tamil (ta)" in prompt
    assert "French (fr)" in prompt
    assert "Spanish (es)" in prompt
    assert "Hinglish" not in prompt

    auto_cfg = _explicit_config(
        language_mode="auto_detect",
        languages=["en", "hi", "mr"],
        transcriber={"provider": "sarvam", "model": "saaras:v4", "language": "en-IN"},
    )
    auto_payload = build_bolna_agent_payload(auto_cfg)
    assert auto_payload["agent_config"]["tasks"][0]["tools_config"]["transcriber"]["provider"] == "sarvam"
    assert auto_payload["agent_config"]["tasks"][0]["tools_config"]["transcriber"]["language"] == "en-IN"
    assert "detect the candidate's preferred language" in auto_payload["agent_prompts"]["task_1"]["system_prompt"]

    with pytest.raises(ValidationError):
        _explicit_config(transcriber={"provider": "deepgram", "model": "nova-2", "language": "multi"})
    with pytest.raises(ValidationError):
        _explicit_config(languages=["en", "xx-INVALID"])


def test_bolna_voice_discovery_empty_and_error_handling(client):
    secret = "super-secret-discovery-key"

    def ok_handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == f"Bearer {secret}"
        if request.url.path == "/me/voices":
            return httpx.Response(
                200,
                json=[
                    {
                        "voice_id": "voice-abc-123",
                        "name": "Nisha",
                        "provider": "elevenlabs",
                        "model": "eleven_turbo_v2_5",
                        "language": "en-IN",
                        "accent": "Indian",
                    }
                ],
            )
        return httpx.Response(200, json=[])

    http = httpx.Client(transport=httpx.MockTransport(ok_handler))
    agent_client = BolnaAgentClient(api_key=SecretStr(secret), client=http)
    client.app.dependency_overrides[get_bolna_agent_client] = lambda: agent_client
    try:
        resp = client.get("/api/bolna/voices")
        assert resp.status_code == 200
        voices = resp.json()
        assert len(voices) == 1
        assert voices[0]["voice_id"] == "voice-abc-123"
        assert voices[0]["name"] == "Nisha"
        assert voices[0]["provider"] == "elevenlabs"
    finally:
        agent_client.close()
        http.close()
        client.app.dependency_overrides.pop(get_bolna_agent_client, None)

    # Empty voice list
    empty_http = httpx.Client(transport=httpx.MockTransport(lambda _req: httpx.Response(200, json=[])))
    empty_client = BolnaAgentClient(api_key=SecretStr(secret), client=empty_http)
    try:
        assert empty_client.list_voices() == []
    finally:
        empty_client.close()
        empty_http.close()

    # Discovery API error sanitized
    err_http = httpx.Client(
        transport=httpx.MockTransport(lambda _req: httpx.Response(500, json={"error": f"boom {secret}"}))
    )
    err_client = BolnaAgentClient(api_key=SecretStr(secret), client=err_http)
    try:
        with pytest.raises(BolnaAgentAPIError) as exc_info:
            err_client.list_voices()
        assert secret not in str(exc_info.value)
    finally:
        err_client.close()
        err_http.close()


def test_bolna_full_account_discovery_providers_and_telephony(client):
    secret = "super-secret-full-discovery-key"

    def discovery_handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == f"Bearer {secret}"
        if request.url.path == "/me/voices":
            return httpx.Response(200, json=[{"voice_id": "v1", "name": "Asha", "provider": "elevenlabs"}])
        if request.url.path == "/user/tts/custom":
            return httpx.Response(200, json=[])
        if request.url.path == "/providers":
            return httpx.Response(200, json=[{"provider_id": "p1", "provider_name": "OPENAI_API_KEY"}])
        if request.url.path == "/phone-numbers/all":
            return httpx.Response(
                200,
                json=[
                    {"id": "n1", "phone_number": "+919876543210", "telephony_provider": "plivo"},
                    {"id": "n2", "phone_number": "+14155550100", "telephony_provider": "twilio"},
                ],
            )
        return httpx.Response(404)

    http = httpx.Client(transport=httpx.MockTransport(discovery_handler))
    agent_client = BolnaAgentClient(api_key=SecretStr(secret), client=http)
    client.app.dependency_overrides[get_bolna_agent_client] = lambda: agent_client
    try:
        resp = client.get("/api/bolna/discovery")
        assert resp.status_code == 200
        body = resp.json()
        assert len(body["voices"]) == 1
        assert body["account_providers"][0]["provider_name"] == "OPENAI_API_KEY"
        assert body["account_providers"][0]["inferred_provider"] == "openai"
        assert body["telephony_providers"] == ["plivo", "twilio"]
        assert body["errors"] == {}
    finally:
        agent_client.close()
        http.close()
        client.app.dependency_overrides.pop(get_bolna_agent_client, None)

    # Partial discovery failure + empty lists are handled gracefully without leaking secrets
    def partial_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/providers":
            return httpx.Response(502, json={"detail": f"upstream error {secret}"})
        return httpx.Response(200, json=[])

    p_http = httpx.Client(transport=httpx.MockTransport(partial_handler))
    p_client = BolnaAgentClient(api_key=SecretStr(secret), client=p_http)
    client.app.dependency_overrides[get_bolna_agent_client] = lambda: p_client
    try:
        resp = client.get("/api/bolna/discovery")
        assert resp.status_code == 200
        body = resp.json()
        assert body["voices"] == []
        assert body["telephony_providers"] == []
        assert "providers" in body["errors"]
        assert secret not in body["errors"]["providers"]
    finally:
        p_client.close()
        p_http.close()
        client.app.dependency_overrides.pop(get_bolna_agent_client, None)


def test_bolna_agent_client_create_get_and_error_handling():
    secret = "super-secret-bolna-key-should-not-leak"
    seen_requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append(request)
        assert request.headers["Authorization"] == f"Bearer {secret}"
        if request.method == "POST":
            return httpx.Response(
                201,
                json={"agent_id": AGENT_UUID, "state": "created", "version_id": str(uuid4())},
            )
        return httpx.Response(200, json={"id": AGENT_UUID, "agent_name": "HR Screening Agent"})

    http = httpx.Client(transport=httpx.MockTransport(handler))
    client = BolnaAgentClient(api_key=SecretStr(secret), client=http)
    try:
        result = client.create_agent(_explicit_config())
        assert result.agent_id == AGENT_UUID
        assert result.state == "created"
        remote = client.get_agent(AGENT_UUID)
        assert remote["id"] == AGENT_UUID
    finally:
        client.close()
        http.close()

    assert seen_requests[0].url == httpx.URL("https://api.bolna.ai/v2/agent")
    assert seen_requests[1].url == httpx.URL(f"https://api.bolna.ai/v2/agent/{AGENT_UUID}")

    def failing_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"detail": f"invalid voice_id for key {secret}"})

    fail_http = httpx.Client(transport=httpx.MockTransport(failing_handler))
    fail_client = BolnaAgentClient(api_key=SecretStr(secret), client=fail_http)
    try:
        with pytest.raises(BolnaAgentAPIError) as exc_info:
            fail_client.create_agent(_explicit_config())
        assert "HTTP 400" in str(exc_info.value)
        assert "invalid voice_id" in str(exc_info.value)
        assert secret not in str(exc_info.value)
    finally:
        fail_client.close()
        fail_http.close()


def test_missing_credentials_rejected():
    settings = BolnaSettings(bolna_api_key=None, bolna_calls_enabled=False, _env_file=None)
    with pytest.raises(BolnaAgentCredentialsMissing):
        BolnaAgentClient.from_settings(settings)


def test_bolna_agent_routes_persistence_and_duplicate_guard(client, tmp_path, monkeypatch):
    monkeypatch.setenv("BOLNA_AGENT_ID", "")
    monkeypatch.setenv("BOLNA_CALLS_ENABLED", "false")
    store = BolnaAgentStateStore(path=tmp_path / "bolna_agent_state.json")

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["agent_config"]["agent_name"] == "POC Recruiter"
        assert body["agent_config"]["tasks"][0]["tools_config"]["synthesizer"]["provider_config"]["voice_id"] == "voice-abc-123"
        return httpx.Response(
            201,
            json={"agent_id": AGENT_UUID, "state": "created", "version_id": "22222222-3333-4444-8555-666666666666"},
        )

    http = httpx.Client(transport=httpx.MockTransport(handler))
    mock_agent_client = BolnaAgentClient(api_key=SecretStr("offline-test-key"), client=http)

    client.app.dependency_overrides[get_bolna_agent_state_store] = lambda: store
    client.app.dependency_overrides[get_bolna_agent_client] = lambda: mock_agent_client
    try:
        initial = client.get("/api/bolna/agent")
        assert initial.status_code == 200
        assert initial.json()["configured"] is False

        valid_payload = _explicit_config(
            agent_name="POC Recruiter",
            company_name="TestCo",
            synthesizer={
                "provider": "elevenlabs",
                "model": "eleven_turbo_v2_5",
                "voice": "Nisha",
                "voice_id": "voice-abc-123",
            },
        ).model_dump(mode="json")

        created = client.post("/api/bolna/agent", json=valid_payload)
        assert created.status_code == 201
        assert created.json()["agent_id"] == AGENT_UUID
        assert "offline-test-key" not in created.text

        dup = client.post("/api/bolna/agent", json=valid_payload)
        assert dup.status_code == 409

        status_after = client.get("/api/bolna/agent")
        assert status_after.status_code == 200
        assert status_after.json()["configured"] is True
        assert status_after.json()["agent_id"] == AGENT_UUID
        assert status_after.json()["source"] == "created_state"

        rejected_multi = client.post(
            "/api/bolna/agent",
            json={**valid_payload, "transcriber": {"provider": "deepgram", "model": "nova-2", "language": "multi"}, "allow_duplicate": True},
        )
        assert rejected_multi.status_code == 422
    finally:
        mock_agent_client.close()
        http.close()
        client.app.dependency_overrides.pop(get_bolna_agent_state_store, None)
        client.app.dependency_overrides.pop(get_bolna_agent_client, None)


def test_bolna_catalogue_and_compatibility_validation(client):
    cat_resp = client.get("/api/bolna/catalogue")
    assert cat_resp.status_code == 200
    cat = cat_resp.json()
    llm_providers = {p["api_value"]: p for p in cat["llm_providers"]}
    stt_providers = {p["api_value"]: p for p in cat["transcriber_providers"]}
    tel_providers = {p["api_value"] for p in cat["telephony_providers"]}

    assert "openai" in llm_providers
    assert "sarvam" in stt_providers
    assert "sarvam" not in tel_providers
    assert "deepgram" not in tel_providers
    assert "plivo" in tel_providers

    # Reject Deepgram model under Sarvam
    with pytest.raises(ValidationError, match="not compatible"):
        _explicit_config(transcriber={"provider": "sarvam", "model": "nova-2", "language": "hi"})

    # Reject Sarvam as telephony provider even with advanced_override
    with pytest.raises(ValidationError, match="not a Bolna telephony provider"):
        _explicit_config(telephony={"provider": "sarvam"}, advanced_override=True)

    # Reject unsupported LLM provider/model combination
    with pytest.raises(ValidationError, match="not compatible"):
        _explicit_config(llm={"provider": "openai", "model": "claude-haiku-4-5"})

    # Reject unsupported language for English-only Deepgram Nova-3
    with pytest.raises(ValidationError, match="not verified"):
        _explicit_config(transcriber={"provider": "deepgram", "model": "nova-3", "language": "hi"})

    # Valid Sarvam Hinglish configuration succeeds
    sarvam_cfg = _explicit_config(
        transcriber={"provider": "sarvam", "model": "saaras:v4", "language": "hi"},
        telephony={"provider": "plivo"},
    )
    payload = build_bolna_agent_payload(sarvam_cfg)
    assert payload["agent_config"]["tasks"][0]["tools_config"]["transcriber"]["provider"] == "sarvam"
    assert payload["agent_config"]["tasks"][0]["tools_config"]["input"]["provider"] == "plivo"


def test_bolna_telephony_readiness_and_number_selection(client, tmp_path, monkeypatch):
    monkeypatch.setenv("BOLNA_AGENT_ID", "")
    monkeypatch.setenv("BOLNA_CALLS_ENABLED", "false")
    store = BolnaAgentStateStore(path=tmp_path / "bolna_agent_state.json")
    cfg = _explicit_config(telephony={"provider": "plivo"})
    from app.calls.bolna_agent import BolnaAgentCreateResult

    store.save(cfg, BolnaAgentCreateResult(agent_id=AGENT_UUID, state="created"))

    # 1. Empty phone-number account shows clear actionable blocker
    def empty_numbers_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == f"/v2/agent/{AGENT_UUID}":
            return httpx.Response(200, json={"id": AGENT_UUID, "state": "created", "agent_name": "HR Agent"})
        if request.url.path == "/phone-numbers/all":
            return httpx.Response(200, json=[])
        return httpx.Response(404)

    empty_http = httpx.Client(transport=httpx.MockTransport(empty_numbers_handler))
    empty_client = BolnaAgentClient(api_key=SecretStr("offline-key"), client=empty_http)
    client.app.dependency_overrides[get_bolna_agent_state_store] = lambda: store
    client.app.dependency_overrides[get_optional_bolna_agent_client] = lambda: empty_client
    try:
        resp = client.get("/api/bolna/readiness")
        assert resp.status_code == 200
        body = resp.json()
        assert body["remote_agent_found"] is True
        assert body["phone_number_configured"] is False
        assert body["ready_for_test_call"] is False
        assert any("No outbound phone number is configured" in b for b in body["blockers"])
        assert any("BOLNA_CALLS_ENABLED is false" in b for b in body["blockers"])
        assert body["exotel_connected"] is None
    finally:
        empty_client.close()
        empty_http.close()

    # 2. Discovered numbers: compatible Plivo number selects cleanly, incompatible Twilio number is rejected
    def numbers_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == f"/v2/agent/{AGENT_UUID}":
            return httpx.Response(200, json={"id": AGENT_UUID, "state": "created"})
        if request.url.path == "/phone-numbers/all":
            return httpx.Response(
                200,
                json=[
                    {"id": "n1", "phone_number": "+919876543210", "telephony_provider": "plivo", "rented": True},
                    {"id": "n2", "phone_number": "+14155550100", "telephony_provider": "twilio", "rented": True},
                    {"id": "n3", "phone_number": "+919876543211", "telephony_provider": "plivo", "rented": False},
                ],
            )
        return httpx.Response(404)

    num_http = httpx.Client(transport=httpx.MockTransport(numbers_handler))
    num_client = BolnaAgentClient(api_key=SecretStr("offline-key"), client=num_http)
    client.app.dependency_overrides[get_bolna_agent_client] = lambda: num_client
    client.app.dependency_overrides[get_optional_bolna_agent_client] = lambda: num_client
    try:
        bad_provider = client.post("/api/bolna/telephony/select-number", json={"phone_number": "+14155550100"})
        assert bad_provider.status_code == 422
        assert "incompatible" in bad_provider.json()["detail"]

        inactive_num = client.post("/api/bolna/telephony/select-number", json={"phone_number": "+919876543211"})
        assert inactive_num.status_code == 422

        ok_select = client.post("/api/bolna/telephony/select-number", json={"phone_number": "+919876543210"})
        assert ok_select.status_code == 200
        data = ok_select.json()
        assert data["phone_number_configured"] is True
        assert data["selected_phone_number"] == "+919876543210"
        assert data["selected_phone_telephony_provider"] == "plivo"
        assert data["calls_enabled"] is False
        assert data["ready_for_test_call"] is False
    finally:
        num_client.close()
        num_http.close()
        client.app.dependency_overrides.pop(get_bolna_agent_state_store, None)
        client.app.dependency_overrides.pop(get_bolna_agent_client, None)
        client.app.dependency_overrides.pop(get_optional_bolna_agent_client, None)


def test_bolna_adapter_forwards_from_phone_number_when_configured():
    from app.calls.bolna import BolnaAdapter
    from app.calls.types import ProviderCallRequest

    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"execution_id": str(uuid4()), "status": "queued"})

    http = httpx.Client(transport=httpx.MockTransport(handler))
    adapter = BolnaAdapter(api_key=SecretStr("offline-secret"), agent_id=AGENT_UUID, enabled=True, client=http)
    try:
        adapter.start_call(
            ProviderCallRequest(
                call_id=uuid4(),
                idempotency_key="exophone-test-1",
                recipient_phone_number="+919876543210",
                job_title="Backend Engineer",
                job_description="FastAPI",
                from_phone_number="+918045678900",
            )
        )
        assert seen[0]["from_phone_number"] == "+918045678900"
        assert seen[0]["recipient_phone_number"] == "+919876543210"
    finally:
        adapter.close()
        http.close()


def test_bolna_adapter_surfaces_sanitized_http_400_detail():
    from app.calls.bolna import BolnaAdapter
    from app.calls.providers import ProviderRejectedCall
    from app.calls.types import ProviderCallRequest

    secret = "super-secret-call-key"
    http = httpx.Client(
        transport=httpx.MockTransport(
            lambda _req: httpx.Response(
                400,
                json={"message": f"from_phone_number is required for exotel (key {secret})"},
            )
        )
    )
    adapter = BolnaAdapter(api_key=SecretStr(secret), agent_id=AGENT_UUID, enabled=True, client=http)
    try:
        with pytest.raises(ProviderRejectedCall) as exc_info:
            adapter.start_call(
                ProviderCallRequest(
                    call_id=uuid4(),
                    idempotency_key="err-400-test",
                    recipient_phone_number="+919876543210",
                    job_title="Backend Engineer",
                    job_description="FastAPI",
                )
            )
        assert "HTTP 400" in str(exc_info.value)
        assert "from_phone_number is required for exotel" in str(exc_info.value)
        assert secret not in str(exc_info.value)
    finally:
        adapter.close()
        http.close()


def test_multi_agent_selection_overrides_env_fallback(client, tmp_path, monkeypatch):
    env_agent_id = "99999999-8888-4777-8666-555555555555"
    second_agent_id = "22222222-3333-4444-8555-666666666666"
    monkeypatch.setenv("BOLNA_AGENT_ID", env_agent_id)
    monkeypatch.setenv("BOLNA_FROM_PHONE_NUMBER", "+910000000000")
    monkeypatch.setenv("BOLNA_CALLS_ENABLED", "false")
    store = BolnaAgentStateStore(path=tmp_path / "bolna_agent_state.json")

    from app.calls.bolna_agent import BolnaAgentCreateResult, resolve_bolna_agent_id, resolve_from_phone_number

    cfg = _explicit_config(agent_name="Agent One")
    store.save(cfg, BolnaAgentCreateResult(agent_id=AGENT_UUID, state="created"))
    cfg2 = _explicit_config(agent_name="Agent Two")
    store.save(cfg2, BolnaAgentCreateResult(agent_id=second_agent_id, state="created"))

    settings = BolnaSettings(_env_file=None)
    # UI/store selection takes precedence over env fallback
    assert resolve_bolna_agent_id(settings, store) == second_agent_id
    assert resolve_from_phone_number(settings, store) == "+910000000000"

    client.app.dependency_overrides[get_bolna_agent_state_store] = lambda: store
    client.app.dependency_overrides[get_optional_bolna_agent_client] = lambda: None
    try:
        status_resp = client.get("/api/bolna/agent")
        assert status_resp.status_code == 200
        data = status_resp.json()
        assert data["agent_id"] == second_agent_id
        assert len(data["agents"]) == 3  # 2 created + 1 env fallback

        # Switch active agent back to Agent One via API
        switched = client.post("/api/bolna/agent/select", json={"agent_id": AGENT_UUID})
        assert switched.status_code == 200
        assert switched.json()["agent_id"] == AGENT_UUID
        assert switched.json()["agent_name"] == "Agent One"
        assert resolve_bolna_agent_id(settings, store) == AGENT_UUID
    finally:
        client.app.dependency_overrides.pop(get_bolna_agent_state_store, None)
        client.app.dependency_overrides.pop(get_optional_bolna_agent_client, None)


def test_readiness_syncs_remote_telephony_provider_over_stale_local_state(client, tmp_path, monkeypatch):
    monkeypatch.setenv("BOLNA_AGENT_ID", "")
    monkeypatch.setenv("BOLNA_CALLS_ENABLED", "false")
    store = BolnaAgentStateStore(path=tmp_path / "bolna_agent_state.json")
    from app.calls.bolna_agent import BolnaAgentCreateResult

    # Local state initially recorded plivo, then agent was updated to exotel in Bolna Studio
    store.save(_explicit_config(telephony={"provider": "plivo"}), BolnaAgentCreateResult(agent_id=AGENT_UUID))

    def remote_exotel_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == f"/v2/agent/{AGENT_UUID}":
            return httpx.Response(
                200,
                json={
                    "id": AGENT_UUID,
                    "state": "created",
                    "agent_config": {
                        "agent_name": "HR Agent",
                        "tasks": [
                            {
                                "tools_config": {
                                    "input": {"provider": "exotel", "format": "wav"},
                                    "transcriber": {"provider": "gemini", "model": "gemini-3.5-transcribe-live", "language": "en"},
                                    "llm_agent": {"llm_config": {"provider": "openai", "model": "gpt-4o-mini"}},
                                    "synthesizer": {"provider": "elevenlabs"},
                                }
                            }
                        ],
                    },
                },
            )
        if request.url.path == "/phone-numbers/all":
            return httpx.Response(
                200,
                json=[{"id": "n1", "phone_number": "+918040269698", "telephony_provider": "exotel", "rented": True}],
            )
        if request.url.path == "/providers":
            return httpx.Response(200, json=[{"provider_name": "EXOTEL_API_KEY"}])
        return httpx.Response(404)

    http = httpx.Client(transport=httpx.MockTransport(remote_exotel_handler))
    agent_client = BolnaAgentClient(api_key=SecretStr("offline-key"), client=http)
    client.app.dependency_overrides[get_bolna_agent_state_store] = lambda: store
    client.app.dependency_overrides[get_optional_bolna_agent_client] = lambda: agent_client
    try:
        resp = client.get("/api/bolna/readiness")
        assert resp.status_code == 200
        body = resp.json()
        assert body["agent_telephony_provider"] == "exotel"
        assert body["selected_phone_number"] == "+918040269698"
        assert body["exotel_connected"] is True
        assert not any("Telephony mismatch" in b for b in body["blockers"])
        # Local store is now synced to remote
        assert store.load().telephony_provider == "exotel"
        assert store.load().transcriber_provider == "gemini"
    finally:
        agent_client.close()
        http.close()
        client.app.dependency_overrides.pop(get_bolna_agent_state_store, None)
        client.app.dependency_overrides.pop(get_optional_bolna_agent_client, None)


def test_call_initiation_uses_active_agent_and_selected_from_number_and_blocks_when_disabled(
    client, tmp_path, monkeypatch
):
    from app.calls.bolna_agent import BolnaAccountPhoneNumber, BolnaAgentCreateResult

    store = BolnaAgentStateStore(path=tmp_path / "bolna_agent_state.json")
    store.save(_explicit_config(telephony={"provider": "exotel"}), BolnaAgentCreateResult(agent_id=AGENT_UUID))
    store.update_selected_phone_number(
        BolnaAccountPhoneNumber(id="n1", phone_number="+918040269698", telephony_provider="exotel", rented=True)
    )

    cand = client.post(
        "/api/candidates",
        json={
            "full_name": "Test Candidate",
            "phone_number": "9876543210",
            "job_title": "QA Engineer",
            "job_description": "Synthetic test",
            "skills": ["Python"],
        },
    )
    assert cand.status_code == 201
    sess = client.post("/api/screening-sessions", json={"candidate_id": cand.json()["id"]})
    assert sess.status_code == 201
    session_id = sess.json()["id"]

    # Blocked when BOLNA_CALLS_ENABLED=false
    monkeypatch.setenv("BOLNA_CALLS_ENABLED", "false")
    blocked = client.post(f"/api/screening-sessions/{session_id}/bolna-call")
    assert blocked.status_code == 503

    # When enabled in isolated test with mocked HTTP, uses active agent_id, selected from_phone_number, and E.164 recipient
    seen_calls = []
    exec_id = str(uuid4())

    def mock_bolna(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/call":
            seen_calls.append(json.loads(request.content))
            return httpx.Response(200, json={"execution_id": exec_id, "status": "queued"})
        return httpx.Response(
            200,
            json={
                "status": "completed",
                "duration": 90,
                "transcript": "Candidate: Yes, 30 days notice period.",
                "summary": "Confirmed 30 days notice.",
                "extracted_data": {"notice_period": "30 days"},
            },
        )

    from app.calls.bolna import BolnaAdapter
    from app.calls.bolna_routes import get_enabled_bolna_adapter

    http = httpx.Client(transport=httpx.MockTransport(mock_bolna))
    # Construct adapter from resolved store agent_id (no hardcoded ID)
    resolved_id = store.get_active_agent_id()
    adapter = BolnaAdapter(api_key=SecretStr("offline-key"), agent_id=resolved_id, enabled=True, client=http)
    client.app.dependency_overrides[get_bolna_agent_state_store] = lambda: store
    client.app.dependency_overrides[get_enabled_bolna_adapter] = lambda: adapter
    try:
        started = client.post(f"/api/screening-sessions/{session_id}/bolna-call")
        assert started.status_code == 201
        assert len(seen_calls) == 1
        assert seen_calls[0]["agent_id"] == AGENT_UUID
        assert seen_calls[0]["from_phone_number"] == "+918040269698"
        assert seen_calls[0]["recipient_phone_number"] == "+919876543210"
        assert "user_data" in seen_calls[0]

        call_id = started.json()["id"]
        synced = client.post(f"/api/calls/{call_id}/bolna-sync")
        assert synced.status_code == 200
        assert synced.json()["result_available"] is True

        updated_sess = client.get(f"/api/screening-sessions/{session_id}").json()
        assert updated_sess["provider_transcript"] == "Candidate: Yes, 30 days notice period."
        assert updated_sess["provider_summary"] == "Confirmed 30 days notice."
        assert updated_sess["provider_call_duration_seconds"] == 90
        assert client.get(f"/api/screening-sessions/{session_id}/evaluation").status_code == 200
    finally:
        adapter.close()
        http.close()
        client.app.dependency_overrides.pop(get_bolna_agent_state_store, None)
        client.app.dependency_overrides.pop(get_enabled_bolna_adapter, None)


def test_readiness_persists_single_compatible_exotel_number_for_call_resolution(client, tmp_path, monkeypatch):
    from app.calls.bolna import BolnaAdapter
    from app.calls.bolna_agent import BolnaAgentCreateResult, resolve_from_phone_number
    from app.calls.bolna_routes import get_enabled_bolna_adapter

    monkeypatch.setenv("BOLNA_AGENT_ID", "")
    monkeypatch.setenv("BOLNA_FROM_PHONE_NUMBER", "")
    monkeypatch.setenv("BOLNA_CALLS_ENABLED", "false")
    store = BolnaAgentStateStore(path=tmp_path / "bolna_agent_state.json")
    store.save(_explicit_config(telephony={"provider": "exotel"}), BolnaAgentCreateResult(agent_id=AGENT_UUID))
    assert store.get_selected_phone_number() == (None, None)

    def remote_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == f"/v2/agent/{AGENT_UUID}":
            return httpx.Response(
                200,
                json={
                    "id": AGENT_UUID,
                    "state": "created",
                    "agent_config": {
                        "agent_name": "HR Agent",
                        "tasks": [{"tools_config": {"input": {"provider": "exotel", "format": "wav"}}}],
                    },
                },
            )
        if request.url.path == "/phone-numbers/all":
            return httpx.Response(
                200,
                json=[{"id": "n1", "phone_number": "+918040269698", "telephony_provider": "exotel", "rented": True}],
            )
        if request.url.path == "/providers":
            return httpx.Response(200, json=[{"provider_name": "EXOTEL_API_KEY"}])
        return httpx.Response(404)

    cand = client.post(
        "/api/candidates",
        json={
            "full_name": "Persist Number Candidate",
            "phone_number": "9876543210",
            "job_title": "QA Engineer",
            "job_description": "Synthetic test",
            "skills": ["Python"],
        },
    )
    assert cand.status_code == 201
    sess = client.post("/api/screening-sessions", json={"candidate_id": cand.json()["id"]})
    assert sess.status_code == 201
    session_id = sess.json()["id"]

    seen_calls = []
    exec_id = str(uuid4())

    def mock_bolna_call(request: httpx.Request) -> httpx.Response:
        seen_calls.append(json.loads(request.content))
        return httpx.Response(200, json={"execution_id": exec_id, "status": "queued"})

    http = httpx.Client(transport=httpx.MockTransport(remote_handler))
    agent_client = BolnaAgentClient(api_key=SecretStr("offline-key"), client=http)
    call_http = httpx.Client(transport=httpx.MockTransport(mock_bolna_call))
    adapter = BolnaAdapter(api_key=SecretStr("offline-key"), agent_id=AGENT_UUID, enabled=True, client=call_http)

    client.app.dependency_overrides[get_bolna_agent_state_store] = lambda: store
    client.app.dependency_overrides[get_optional_bolna_agent_client] = lambda: agent_client
    client.app.dependency_overrides[get_enabled_bolna_adapter] = lambda: adapter
    try:
        readiness = client.get("/api/bolna/readiness")
        assert readiness.status_code == 200
        assert readiness.json()["selected_phone_number"] == "+918040269698"
        assert store.get_selected_phone_number() == ("+918040269698", "exotel")
        assert resolve_from_phone_number(BolnaSettings(_env_file=None), store) == "+918040269698"

        started = client.post(f"/api/screening-sessions/{session_id}/bolna-call")
        assert started.status_code == 201
        assert len(seen_calls) == 1
        assert seen_calls[0]["from_phone_number"] == "+918040269698"
    finally:
        adapter.close()
        call_http.close()
        agent_client.close()
        http.close()
        client.app.dependency_overrides.pop(get_bolna_agent_state_store, None)
        client.app.dependency_overrides.pop(get_optional_bolna_agent_client, None)
        client.app.dependency_overrides.pop(get_enabled_bolna_adapter, None)


def test_readiness_and_call_block_when_no_compatible_exotel_number_resolved(client, tmp_path, monkeypatch):
    from app.calls.bolna import BolnaAdapter
    from app.calls.bolna_agent import BolnaAgentCreateResult
    from app.calls.bolna_routes import get_enabled_bolna_adapter

    monkeypatch.setenv("BOLNA_AGENT_ID", "")
    monkeypatch.setenv("BOLNA_FROM_PHONE_NUMBER", "")
    monkeypatch.setenv("BOLNA_CALLS_ENABLED", "false")
    store = BolnaAgentStateStore(path=tmp_path / "bolna_agent_state.json")
    store.save(_explicit_config(telephony={"provider": "exotel"}), BolnaAgentCreateResult(agent_id=AGENT_UUID))

    def incompatible_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == f"/v2/agent/{AGENT_UUID}":
            return httpx.Response(
                200,
                json={
                    "id": AGENT_UUID,
                    "state": "created",
                    "agent_config": {
                        "agent_name": "HR Agent",
                        "tasks": [{"tools_config": {"input": {"provider": "exotel", "format": "wav"}}}],
                    },
                },
            )
        if request.url.path == "/phone-numbers/all":
            return httpx.Response(
                200,
                json=[{"id": "n1", "phone_number": "+918040269698", "telephony_provider": "plivo", "rented": True}],
            )
        if request.url.path == "/providers":
            return httpx.Response(200, json=[{"provider_name": "EXOTEL_API_KEY"}])
        return httpx.Response(404)

    cand = client.post(
        "/api/candidates",
        json={
            "full_name": "Missing Caller Candidate",
            "phone_number": "9876543211",
            "job_title": "QA Engineer",
            "job_description": "Synthetic test",
            "skills": ["Python"],
        },
    )
    assert cand.status_code == 201
    sess = client.post("/api/screening-sessions", json={"candidate_id": cand.json()["id"]})
    assert sess.status_code == 201
    session_id = sess.json()["id"]

    http = httpx.Client(transport=httpx.MockTransport(incompatible_handler))
    agent_client = BolnaAgentClient(api_key=SecretStr("offline-key"), client=http)
    call_http = httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(500)))
    adapter = BolnaAdapter(api_key=SecretStr("offline-key"), agent_id=AGENT_UUID, enabled=True, client=call_http)

    client.app.dependency_overrides[get_bolna_agent_state_store] = lambda: store
    client.app.dependency_overrides[get_optional_bolna_agent_client] = lambda: agent_client
    client.app.dependency_overrides[get_enabled_bolna_adapter] = lambda: adapter
    try:
        readiness = client.get("/api/bolna/readiness")
        assert readiness.status_code == 200
        body = readiness.json()
        assert body["selected_phone_number"] is None
        assert body["ready_for_test_call"] is False
        assert any("No Exotel caller number is selected" in b for b in body["blockers"])
        assert store.get_selected_phone_number() == (None, None)

        rejected = client.post(f"/api/screening-sessions/{session_id}/bolna-call")
        assert rejected.status_code == 422
        assert "No Exotel caller number is selected" in rejected.json()["detail"]
    finally:
        adapter.close()
        call_http.close()
        agent_client.close()
        http.close()
        client.app.dependency_overrides.pop(get_bolna_agent_state_store, None)
        client.app.dependency_overrides.pop(get_optional_bolna_agent_client, None)
        client.app.dependency_overrides.pop(get_enabled_bolna_adapter, None)
