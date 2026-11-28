from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from app.calls.bolna import BolnaAdapter
from app.calls.bolna_agent import (
    BolnaAccountPhoneNumber,
    BolnaAgentAPIError,
    BolnaAgentClient,
    BolnaAgentCreateConfig,
    BolnaAgentCredentialsMissing,
    BolnaAgentStateStore,
    BolnaDiscoveryRead,
    BolnaVoiceProfile,
    SUPPORTED_BOLNA_LANGUAGES,
    resolve_bolna_agent_id,
    resolve_from_phone_number,
)
from app.calls.bolna_catalogue import BolnaCatalogueRead, get_bolna_catalogue
from app.calls.bolna_sync import BolnaSyncService
from app.calls.providers import ProviderDisabled, ProviderRetrievalError
from app.calls.schemas import (
    BolnaAgentCreateResponse,
    BolnaAgentSelectRequest,
    BolnaAgentStatusRead,
    BolnaPhoneNumberSelectRequest,
    BolnaSyncRead,
    BolnaTelephonyReadinessRead,
    CallRead,
)
from app.calls.service import (
    CallExecutionDisabled,
    CallLifecycleService,
    CallNotFound,
    CallStorageError,
    CandidateNotFound,
    IdempotencyConflict,
    InvalidCallTransition,
    ProviderOperationError,
    UnresolvedCallOutcome,
)
from app.config import BolnaSettings
from app.database import get_db
from app.models import ScreeningSession
from app.recruitment_agent.builder import (
    RecruitmentAgentConfigurationBuilder,
    RecruitmentAgentConfigurationError,
    RecruitmentCandidateNotFound,
    RecruitmentContextConflict,
    RecruitmentScreeningSessionNotFound,
)

router = APIRouter(tags=["Bolna integration"])


def get_bolna_agent_state_store() -> BolnaAgentStateStore:
    return BolnaAgentStateStore()


def get_bolna_agent_client():
    settings = BolnaSettings()
    try:
        client = BolnaAgentClient.from_settings(settings)
    except BolnaAgentCredentialsMissing as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    try:
        yield client
    finally:
        client.close()


def get_optional_bolna_agent_client():
    settings = BolnaSettings()
    if settings.bolna_api_key is None:
        yield None
        return
    client = BolnaAgentClient.from_settings(settings)
    try:
        yield client
    finally:
        client.close()


def get_enabled_bolna_adapter(
    store: BolnaAgentStateStore = Depends(get_bolna_agent_state_store),
):
    settings = BolnaSettings()
    if not settings.bolna_calls_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Bolna integration is disabled by configuration.",
        )
    resolved_id = resolve_bolna_agent_id(settings, store)
    if resolved_id and resolved_id != settings.bolna_agent_id:
        settings = settings.model_copy(update={"bolna_agent_id": resolved_id})
    try:
        adapter = BolnaAdapter.from_settings(settings)
    except ProviderDisabled as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    try:
        yield adapter
    finally:
        adapter.close()


def _resolve_single_compatible_number(
    phone_numbers: list[BolnaAccountPhoneNumber],
    agent_telephony_provider: str | None,
) -> BolnaAccountPhoneNumber | None:
    compatible = [
        n
        for n in phone_numbers
        if n.rented is not False
        and (
            not agent_telephony_provider
            or n.telephony_provider.lower() == agent_telephony_provider.lower()
        )
    ]
    return compatible[0] if len(compatible) == 1 else None


@router.post(
    "/api/screening-sessions/{session_id}/bolna-call",
    response_model=CallRead,
    status_code=status.HTTP_201_CREATED,
)
def create_bolna_screening_call(
    session_id: UUID,
    response: Response,
    db: Session = Depends(get_db),
    adapter: BolnaAdapter = Depends(get_enabled_bolna_adapter),
    store: BolnaAgentStateStore = Depends(get_bolna_agent_state_store),
    client: BolnaAgentClient | None = Depends(get_optional_bolna_agent_client),
) -> CallRead:
    session = db.get(ScreeningSession, session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Screening session not found.")
    settings = BolnaSettings()
    stored = store.load()
    agent_telephony_provider = stored.telephony_provider if stored is not None else None
    from_phone_number = resolve_from_phone_number(settings, store)
    if not from_phone_number and client is not None:
        try:
            phone_numbers = client.list_phone_numbers()
        except BolnaAgentAPIError:
            phone_numbers = []
        chosen = _resolve_single_compatible_number(phone_numbers, agent_telephony_provider)
        if chosen is not None:
            store.update_selected_phone_number(chosen)
            from_phone_number = chosen.phone_number
    if not from_phone_number and agent_telephony_provider and agent_telephony_provider.lower() == "exotel":
        raise HTTPException(
            status_code=422,
            detail=(
                "No Exotel caller number is selected. "
                "Select a compatible Exotel phone number in Bolna Agent settings before initiating a call."
            ),
        )
    try:
        configuration = RecruitmentAgentConfigurationBuilder(db).build(
            session.candidate_id, session.id, include_phone=False
        )
        lifecycle = CallLifecycleService(db, adapter, enabled=True)
        call, created = lifecycle.create_call(
            session.candidate_id,
            f"bolna-screening-{session.id}",
            screening_session_id=session.id,
            agent_configuration=configuration,
            from_phone_number=from_phone_number,
        )
    except (RecruitmentAgentConfigurationError, RecruitmentCandidateNotFound, RecruitmentScreeningSessionNotFound, RecruitmentContextConflict) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except CallExecutionDisabled as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except (CandidateNotFound, CallNotFound) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (IdempotencyConflict, UnresolvedCallOutcome, InvalidCallTransition) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (ProviderOperationError, CallStorageError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if not created:
        # Session-scoped deterministic idempotency ensures a replay returns the
        # stored local record and cannot create another provider execution.
        response.status_code = status.HTTP_200_OK
    return call


@router.post("/api/calls/{call_id}/bolna-sync", response_model=BolnaSyncRead)
def sync_bolna_execution(
    call_id: UUID,
    db: Session = Depends(get_db),
    adapter: BolnaAdapter = Depends(get_enabled_bolna_adapter),
) -> BolnaSyncRead:
    try:
        call, result_available = BolnaSyncService(db, adapter).sync_call(call_id)
        return BolnaSyncRead(call=call, result_available=result_available)
    except CallNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (ProviderRetrievalError, InvalidCallTransition) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except CallStorageError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("/api/calls/bolna-finalizing/stale", response_model=list[CallRead])
def list_stale_bolna_calls(
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
) -> list[CallRead]:
    """Read-only worklist; an operator explicitly triggers sync per call."""
    settings = BolnaSettings()
    return BolnaSyncService.list_stale_finalizing_calls(
        db,
        stale_after_seconds=settings.bolna_finalizing_timeout_seconds,
        limit=limit,
    )


@router.get("/api/bolna/agent", response_model=BolnaAgentStatusRead)
def get_bolna_agent_status(
    store: BolnaAgentStateStore = Depends(get_bolna_agent_state_store),
) -> BolnaAgentStatusRead:
    settings = BolnaSettings()
    registry = store.load_registry()
    active_id = resolve_bolna_agent_id(settings, store)
    agents_list = [
        {
            "agent_id": item.agent_id,
            "agent_name": item.agent_name,
            "company_name": item.company_name,
            "state": item.state,
            "telephony_provider": item.telephony_provider,
            "languages": item.languages,
            "created_at": item.created_at.isoformat(),
            "source": "created_state",
        }
        for item in registry.agents
    ]
    if settings.bolna_agent_id and not any(a["agent_id"] == settings.bolna_agent_id for a in agents_list):
        agents_list.append(
            {
                "agent_id": settings.bolna_agent_id,
                "agent_name": "Environment Fallback Agent",
                "company_name": None,
                "state": "configured",
                "telephony_provider": None,
                "languages": [],
                "created_at": None,
                "source": "env",
            }
        )

    matched_stored = next((item for item in registry.agents if item.agent_id == active_id), None)
    if matched_stored is not None:
        return BolnaAgentStatusRead(
            configured=True,
            agent_id=matched_stored.agent_id,
            source="created_state",
            api_key_configured=settings.bolna_api_key is not None,
            calls_enabled=settings.bolna_calls_enabled,
            agent_name=matched_stored.agent_name,
            company_name=matched_stored.company_name,
            state=matched_stored.state,
            version_id=matched_stored.version_id,
            created_at=matched_stored.created_at,
            llm_provider=matched_stored.llm_provider,
            llm_model=matched_stored.llm_model,
            transcriber_provider=matched_stored.transcriber_provider,
            transcriber_language=matched_stored.transcriber_language,
            language_mode=matched_stored.language_mode,
            languages=matched_stored.languages,
            supported_languages=SUPPORTED_BOLNA_LANGUAGES,
            synthesizer_provider=matched_stored.synthesizer_provider,
            telephony_provider=matched_stored.telephony_provider,
            call_summary_enabled=matched_stored.call_summary_enabled,
            agents=agents_list,
        )
    if active_id:
        return BolnaAgentStatusRead(
            configured=True,
            agent_id=active_id,
            source="env" if active_id == settings.bolna_agent_id else "selected",
            api_key_configured=settings.bolna_api_key is not None,
            calls_enabled=settings.bolna_calls_enabled,
            state="configured",
            supported_languages=SUPPORTED_BOLNA_LANGUAGES,
            agents=agents_list,
        )
    return BolnaAgentStatusRead(
        configured=False,
        agent_id=None,
        source=None,
        api_key_configured=settings.bolna_api_key is not None,
        calls_enabled=settings.bolna_calls_enabled,
        supported_languages=SUPPORTED_BOLNA_LANGUAGES,
        agents=agents_list,
    )


@router.post("/api/bolna/agent/select", response_model=BolnaAgentStatusRead)
def select_active_bolna_agent(
    payload: BolnaAgentSelectRequest,
    store: BolnaAgentStateStore = Depends(get_bolna_agent_state_store),
    client: BolnaAgentClient | None = Depends(get_optional_bolna_agent_client),
) -> BolnaAgentStatusRead:
    settings = BolnaSettings()
    target_id = payload.agent_id.strip()
    known_ids = {item.agent_id for item in store.list_agents()}
    if settings.bolna_agent_id:
        known_ids.add(settings.bolna_agent_id)
    if target_id not in known_ids:
        if client is not None:
            try:
                remote = client.get_agent(target_id)
                store.sync_from_remote(target_id, remote)
            except BolnaAgentAPIError as exc:
                if target_id not in known_ids:
                    raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    store.set_active_agent(target_id)
    return get_bolna_agent_status(store=store)


@router.post(
    "/api/bolna/agent",
    response_model=BolnaAgentCreateResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_bolna_agent(
    payload: BolnaAgentCreateConfig,
    store: BolnaAgentStateStore = Depends(get_bolna_agent_state_store),
    client: BolnaAgentClient = Depends(get_bolna_agent_client),
) -> BolnaAgentCreateResponse:
    settings = BolnaSettings()
    existing_id = resolve_bolna_agent_id(settings, store)
    if existing_id and not payload.allow_duplicate:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"A Bolna agent is already configured ({existing_id}). Set allow_duplicate=true to create another.",
        )
    try:
        result = client.create_agent(payload)
    except BolnaAgentAPIError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    stored = store.save(payload, result)
    return BolnaAgentCreateResponse(
        status="created",
        agent_id=stored.agent_id,
        state=stored.state,
        version_id=stored.version_id,
        agent_name=stored.agent_name,
        company_name=stored.company_name,
        created_at=stored.created_at,
    )


@router.get("/api/bolna/catalogue", response_model=BolnaCatalogueRead)
def read_bolna_catalogue() -> BolnaCatalogueRead:
    return get_bolna_catalogue()


@router.get("/api/bolna/voices", response_model=list[BolnaVoiceProfile])
def list_bolna_voices(
    client: BolnaAgentClient = Depends(get_bolna_agent_client),
) -> list[BolnaVoiceProfile]:
    try:
        return client.list_voices()
    except BolnaAgentAPIError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.get("/api/bolna/discovery", response_model=BolnaDiscoveryRead)
def discover_bolna_options(
    client: BolnaAgentClient = Depends(get_bolna_agent_client),
) -> BolnaDiscoveryRead:
    return client.discover_account_options()


def _build_readiness(
    *,
    settings: BolnaSettings,
    store: BolnaAgentStateStore,
    client: BolnaAgentClient | None,
) -> BolnaTelephonyReadinessRead:
    stored = store.load()
    agent_id = resolve_bolna_agent_id(settings, store)
    agent_configured = bool(agent_id)
    api_key_configured = settings.bolna_api_key is not None or client is not None
    blockers: list[str] = []

    if not api_key_configured:
        blockers.append("BOLNA_API_KEY is not configured in backend .env.")
    if not agent_configured:
        blockers.append("No Bolna agent is configured yet. Create or configure an agent first.")

    remote_agent_found: bool | None = None
    agent_status: str | None = stored.state if stored and stored.agent_id == agent_id else None
    agent_name: str | None = stored.agent_name if stored and stored.agent_id == agent_id else None
    agent_telephony_provider: str | None = (
        stored.telephony_provider if stored and stored.agent_id == agent_id else None
    )
    phone_numbers = []
    account_providers: list[str] = []
    exotel_connected: bool | None = None
    discovery_error: str | None = None

    if client is not None:
        if agent_id:
            try:
                remote = client.get_agent(agent_id)
                remote_agent_found = True
                synced = store.sync_from_remote(agent_id, remote)
                if synced is not None:
                    agent_status = synced.state
                    agent_name = synced.agent_name
                    agent_telephony_provider = synced.telephony_provider
                else:
                    agent_status = str(remote.get("state") or remote.get("status") or agent_status or "created")
                    if not agent_name and remote.get("agent_name"):
                        agent_name = str(remote["agent_name"])
            except BolnaAgentAPIError as exc:
                remote_agent_found = False
                blockers.append(f"Configured Bolna agent could not be verified: {exc}")
        try:
            phone_numbers = client.list_phone_numbers()
        except BolnaAgentAPIError as exc:
            discovery_error = str(exc)
            blockers.append(f"Could not retrieve Bolna account phone numbers: {exc}")
        try:
            providers = client.list_providers()
            account_providers = [p.provider_name for p in providers]
            exotel_connected = any("EXOTEL" in name.upper() for name in account_providers)
        except BolnaAgentAPIError:
            exotel_connected = None

    if agent_telephony_provider and agent_telephony_provider.lower() == "exotel" and exotel_connected is False:
        blockers.append(
            "Exotel integration is not connected in Bolna (Settings -> Integrations -> Exotel: "
            "API Key, API Token, Account SID, subdomain 'api.exotel.com' for Singapore, App ID, and ExoPhone)."
        )

    phone_number_configured = len(phone_numbers) > 0
    if client is not None and discovery_error is None and not phone_number_configured:
        blockers.append(
            "No outbound phone number is configured in your Bolna account. "
            "Configure a supported number in Bolna before initiating calls."
        )

    selected_phone_number, selected_phone_provider = store.get_selected_phone_number()
    if not selected_phone_number:
        selected_phone_number = settings.bolna_from_phone_number

    if selected_phone_number and phone_numbers:
        matched = next((n for n in phone_numbers if n.phone_number == selected_phone_number), None)
        if matched is None:
            blockers.append(
                f"Previously selected phone number {selected_phone_number} is no longer present in your Bolna account."
            )
            selected_phone_number = None
            selected_phone_provider = None
        else:
            selected_phone_provider = matched.telephony_provider
            if matched.rented is False:
                blockers.append(f"Selected phone number {selected_phone_number} is not currently active/rented.")

    if not selected_phone_number and phone_numbers:
        chosen = _resolve_single_compatible_number(phone_numbers, agent_telephony_provider)
        if chosen is not None:
            selected_phone_number = chosen.phone_number
            selected_phone_provider = chosen.telephony_provider
            store.update_selected_phone_number(chosen)

    if (
        selected_phone_provider
        and agent_telephony_provider
        and selected_phone_provider.lower() != agent_telephony_provider.lower()
    ):
        blockers.append(
            f"Telephony mismatch: selected number uses '{selected_phone_provider}', "
            f"while the configured agent uses '{agent_telephony_provider}'."
        )

    if (
        not selected_phone_number
        and agent_telephony_provider
        and agent_telephony_provider.lower() == "exotel"
        and (phone_number_configured or client is None)
    ):
        blockers.append(
            "No Exotel caller number is selected. Select a compatible Exotel phone number before initiating calls."
        )

    if not settings.bolna_calls_enabled:
        blockers.append("BOLNA_CALLS_ENABLED is false (outbound calling is disabled for safety).")

    ready_for_test_call = (
        api_key_configured
        and agent_configured
        and remote_agent_found is True
        and phone_number_configured
        and bool(selected_phone_number)
        and settings.bolna_calls_enabled
        and len(blockers) == 0
    )

    return BolnaTelephonyReadinessRead(
        api_key_configured=api_key_configured,
        agent_configured=agent_configured,
        agent_id=agent_id,
        agent_name=agent_name,
        agent_status=agent_status,
        remote_agent_found=remote_agent_found,
        agent_telephony_provider=agent_telephony_provider,
        phone_number_configured=phone_number_configured,
        phone_numbers=[n.model_dump(mode="json") for n in phone_numbers],
        selected_phone_number=selected_phone_number,
        selected_phone_telephony_provider=selected_phone_provider,
        exotel_connected=exotel_connected,
        account_providers=account_providers,
        calls_enabled=settings.bolna_calls_enabled,
        ready_for_test_call=ready_for_test_call,
        blockers=blockers,
        discovery_error=discovery_error,
    )


@router.get("/api/bolna/readiness", response_model=BolnaTelephonyReadinessRead)
def get_bolna_readiness(
    store: BolnaAgentStateStore = Depends(get_bolna_agent_state_store),
    client: BolnaAgentClient | None = Depends(get_optional_bolna_agent_client),
) -> BolnaTelephonyReadinessRead:
    settings = BolnaSettings()
    return _build_readiness(settings=settings, store=store, client=client)


@router.post("/api/bolna/telephony/select-number", response_model=BolnaTelephonyReadinessRead)
def select_bolna_phone_number(
    payload: BolnaPhoneNumberSelectRequest,
    store: BolnaAgentStateStore = Depends(get_bolna_agent_state_store),
    client: BolnaAgentClient = Depends(get_bolna_agent_client),
) -> BolnaTelephonyReadinessRead:
    settings = BolnaSettings()
    stored = store.load()
    agent_id = resolve_bolna_agent_id(settings, store)
    if not agent_id:
        raise HTTPException(status_code=404, detail="No Bolna agent is configured yet.")

    try:
        numbers = client.list_phone_numbers()
    except BolnaAgentAPIError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    matched = next((n for n in numbers if n.phone_number == payload.phone_number.strip()), None)
    if matched is None:
        raise HTTPException(
            status_code=404,
            detail=f"Phone number {payload.phone_number} was not found in your Bolna account.",
        )
    if matched.rented is False:
        raise HTTPException(
            status_code=422,
            detail=f"Phone number {matched.phone_number} is not active/rented.",
        )
    if (
        stored is not None
        and stored.telephony_provider
        and matched.telephony_provider.lower() != stored.telephony_provider.lower()
    ):
        raise HTTPException(
            status_code=422,
            detail=(
                f"Phone number {matched.phone_number} uses '{matched.telephony_provider}', "
                f"which is incompatible with the agent's '{stored.telephony_provider}' configuration."
            ),
        )

    store.update_selected_phone_number(matched)
    return _build_readiness(settings=settings, store=store, client=client)


@router.get("/api/bolna/agent/remote")
def get_remote_bolna_agent(
    store: BolnaAgentStateStore = Depends(get_bolna_agent_state_store),
    client: BolnaAgentClient = Depends(get_bolna_agent_client),
) -> dict:
    settings = BolnaSettings()
    agent_id = resolve_bolna_agent_id(settings, store)
    if not agent_id:
        raise HTTPException(status_code=404, detail="No Bolna agent is configured yet.")
    try:
        return client.get_agent(agent_id)
    except BolnaAgentAPIError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
