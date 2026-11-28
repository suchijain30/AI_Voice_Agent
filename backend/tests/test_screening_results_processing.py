from uuid import UUID

import httpx
from pydantic import SecretStr
from sqlalchemy.orm import sessionmaker

import app.main as main_module
from app.calls.bolna import BolnaAdapter
from app.calls.bolna_routes import get_enabled_bolna_adapter


def _create_candidate(client):
    response = client.post(
        "/api/candidates",
        json={
            "full_name": "Priya Sharma",
            "phone_number": "+91 98765 11122",
            "email": "priya@example.com",
            "job_title": "Backend Engineer",
            "job_description": "Build FastAPI services and PostgreSQL schemas.",
            "years_of_experience": 5.0,
            "skills": ["Python", "FastAPI", "PostgreSQL"],
            "location": "Bengaluru",
        },
    )
    assert response.status_code == 201
    return response.json()


def test_list_candidate_screening_sessions_and_process_results(client):
    candidate = _create_candidate(client)
    first = client.post("/api/screening-sessions", json={"candidate_id": candidate["id"]})
    assert first.status_code == 201
    session_id = first.json()["id"]

    listed = client.get(f"/api/candidates/{candidate['id']}/screening-sessions")
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()] == [session_id]

    # No provider data yet -> honest 409 conflict without fabricating results.
    empty_process = client.post(f"/api/screening-sessions/{session_id}/process-results")
    assert empty_process.status_code == 409

    # Completed Bolna sync automatically populates answers, provenance, evaluation, and session status.
    execution_id = "223e4567-e89b-42d3-a456-426614174000"
    queued_payload = {"execution_id": execution_id, "status": "queued"}
    completed_payload = {
        "status": "completed",
        "duration": 145,
        "transcript": "Candidate: Yes, I am exploring opportunities. I have 5 years total and 4 years relevant experience in Python, FastAPI. Expected CTC is 24 LPA and notice period is 30 days. Based in Bengaluru, hybrid works. Available Friday at 3 PM.",
        "summary": "Candidate is interested with 5 years experience and 30-day notice period.",
        "extracted_data": {
            "willing_to_continue": "Yes",
            "exploring_opportunities": "Yes, exploring opportunities",
            "total_experience_years": 5,
            "relevant_experience_years": 4,
            "skills_and_technologies": ["Python", "FastAPI"],
            "expected_compensation": "24 LPA",
            "notice_period": "30 days",
            "location_and_work_arrangement": "Bengaluru, hybrid",
            "interview_availability": "Friday afternoon",
        },
    }

    def handler(request):
        return httpx.Response(200, json=queued_payload if request.method == "POST" else completed_payload)

    http = httpx.Client(transport=httpx.MockTransport(handler))
    adapter = BolnaAdapter(api_key=SecretStr("offline-secret"), agent_id="agent-test", enabled=True, client=http)
    previous = client.app.dependency_overrides.get(get_enabled_bolna_adapter)
    client.app.dependency_overrides[get_enabled_bolna_adapter] = lambda: adapter
    try:
        call_resp = client.post(f"/api/screening-sessions/{session_id}/bolna-call")
        assert call_resp.status_code == 201
        call_id = call_resp.json()["id"]

        sync_resp = client.post(f"/api/calls/{call_id}/bolna-sync")
        assert sync_resp.status_code == 200
        assert sync_resp.json()["result_available"] is True
    finally:
        adapter.close()
        http.close()
        if previous is None:
            client.app.dependency_overrides.pop(get_enabled_bolna_adapter, None)
        else:
            client.app.dependency_overrides[get_enabled_bolna_adapter] = previous

    session_resp = client.get(f"/api/screening-sessions/{session_id}")
    assert session_resp.status_code == 200
    assert session_resp.json()["status"] == "completed"
    assert session_resp.json()["provider_call_duration_seconds"] == 145

    answers_resp = client.get(f"/api/screening-sessions/{session_id}/answers")
    assert answers_resp.status_code == 200
    answers_by_key = {item["question_key"]: item for item in answers_resp.json()}
    assert answers_by_key["notice_period"]["information_source"] == "explicit"
    assert answers_by_key["interview_availability"]["information_source"] == "inferred"

    eval_resp = client.get(f"/api/screening-sessions/{session_id}/evaluation")
    assert eval_resp.status_code == 200
    evaluation = eval_resp.json()
    assert evaluation["advisory_recommendation"] == "proceed_to_human_review"
    assert evaluation["total_experience_years"] == 5.0
    assert evaluation["relevant_experience_years"] == 4.0
    assert evaluation["skills"] == ["Python", "FastAPI"]
    assert evaluation["field_sources"]["notice_period"] == "explicit"
    assert "current compensation" in evaluation["missing_information"]


def test_recorded_transcript_extraction_maps_to_brd_schema(client):
    from app.models import Call, ScreeningSession

    cand_resp = client.post(
        "/api/candidates",
        json={
            "full_name": "Suchi Jain",
            "phone_number": "+91 98765 43210",
            "email": "suchi@example.com",
            "job_title": "Software Engineer",
            "job_description": "Build ML and AI engineering services.",
            "years_of_experience": 2.0,
            "skills": ["Python", "Machine Learning"],
            "location": "Pune",
        },
    )
    assert cand_resp.status_code == 201
    candidate = cand_resp.json()

    sess_resp = client.post("/api/screening-sessions", json={"candidate_id": candidate["id"]})
    assert sess_resp.status_code == 201
    session_id = sess_resp.json()["id"]

    recorded_transcript = """assistant: Hello suchi jain, this is an AI recruitment assistant calling on behalf of Deepak Industries regarding your application for the Software Engineer role. Is this a good time to speak for a few minutes?
user: Yes, it's good time here. We can have the conversation.
assistant:  Thank you for confirming! To start, are you currently exploring new job opportunities?
user: Yes.
assistant: Great to hear! How many years of total professional work experience do you have?
user: Thank you.
user: two years experience two years
assistant: Thank you for sharing that. Out of your total experience, how much of that is relevant to the Software Engineer role?
user: two years only from starting two years I am working in
user: working as software engineer so two years relevant experience
assistant:  Got it, you have two years of relevant experience as a Software Engineer. Which skills or technologies have you used that are relevant to this role?
user: machine learning Python data science AI engineering
assistant:  Thank you for sharing your skills! Just to clarify, could you provide a brief example of how you've used these skills in your previous work?
user: I have worked as a software engineer so there places I have used these skills.
assistant:  Thank you for that information. If you are comfortable sharing, what is your current compensation?
user: telecom
assistant: I appreciate your response, but could you please clarify if you meant to share your current compensation amount? If you're not
user: No, thank you.
assistant: Understood, thank
user: No, thank you.
assistant:  Thank you for letting me know. Moving on, what compensation range are you expecting for your next role?
user: that I will tell you later.
assistant:  That's perfectly fine! What is your notice period, and when could you potentially join?
user: 30 days after 30 days.
assistant:  Thank you for that information. Where are you currently located, and what work arrangement do you prefer?
user: I am currently located in Pune and hybrid or on offsite office.
assistant:  Thank you for sharing your location and work arrangement preference. Lastly, when would you be available for a follow-up interview?
user: Tomorrow, after day tomorrow, any time when you are okay.
assistant: Thank you for your flexibility! I will note that you are available for a follow-up interview tomorrow or the day
user: Okay, thank you."""

    summary_text = (
        "Suchi confirmed she is exploring new opportunities with 2 years of experience in "
        "machine learning, Python, data science, and AI engineering, 30-day notice period, Pune (hybrid/office)."
    )

    from app.database import get_db

    db_gen = client.app.dependency_overrides[get_db]()
    db = next(db_gen)
    try:
        call = Call(
            candidate_id=UUID(candidate["id"]),
            provider="bolna",
            idempotency_key=f"test-brd-{session_id}",
            status="completed",
        )
        db.add(call)
        db.flush()
        session = db.get(ScreeningSession, UUID(session_id))
        session.call_id = call.id
        session.provider_transcript = recorded_transcript
        session.provider_extracted_data = {
            "General": {"Call Summary": {"subjective": summary_text}}
        }
        db.commit()
    finally:
        db_gen.close()

    processed = client.post(f"/api/screening-sessions/{session_id}/process-results")
    assert processed.status_code == 200

    answers_resp = client.get(f"/api/screening-sessions/{session_id}/answers")
    assert answers_resp.status_code == 200
    answers_by_key = {item["question_key"]: item for item in answers_resp.json()}
    assert answers_by_key["willing_to_continue"]["is_missing"] is False
    assert answers_by_key["total_experience_years"]["normalized_value"] == 2
    assert answers_by_key["relevant_experience_years"]["normalized_value"] == 2
    assert answers_by_key["skills_and_technologies"]["normalized_value"] == [
        "Machine Learning",
        "Python",
        "Data Science",
        "AI Engineering",
    ]
    assert answers_by_key["current_compensation"]["is_missing"] is True
    assert answers_by_key["expected_compensation"]["is_missing"] is True
    assert answers_by_key["notice_period"]["normalized_value"] == "30 days"

    eval_resp = client.get(f"/api/screening-sessions/{session_id}/evaluation")
    assert eval_resp.status_code == 200
    evaluation = eval_resp.json()
    assert evaluation["work_arrangement_preference"] == "Hybrid / office"

    brd = evaluation["brd_result"]
    assert set(brd.keys()) == {
        "candidate_name",
        "job_title",
        "call_status",
        "total_experience",
        "relevant_experience",
        "current_salary",
        "expected_salary",
        "notice_period",
        "location",
        "skills",
        "interest_level",
        "interview_availability",
        "missing_information",
        "screening_summary",
        "recommendation",
        "recommendation_reason",
        "next_action",
    }
    assert brd["candidate_name"] == "Suchi Jain"
    assert brd["job_title"] == "Software Engineer"
    assert brd["call_status"] == "completed"
    assert brd["total_experience"] == 2
    assert brd["relevant_experience"] == 2
    assert brd["current_salary"] is None
    assert brd["expected_salary"] is None
    assert brd["notice_period"] == "30 days"
    assert brd["location"] == "Pune"
    assert brd["skills"] == ["Machine Learning", "Python", "Data Science", "AI Engineering"]
    assert brd["interest_level"] == "interested"
    assert brd["interview_availability"] == "Tomorrow or the day after"
    assert "current compensation (declined to disclose)" in brd["missing_information"]
    assert "expected compensation (required; deferred by candidate)" in brd["missing_information"]
    assert brd["screening_summary"] == summary_text
    assert brd["recommendation"] == "request_more_information"
    assert "Advisory only" in brd["recommendation_reason"]


def test_reprocessing_incomplete_session_with_empty_answers_populates_transcript_results(client):
    from app.models import ScreeningSession

    candidate = _create_candidate(client)
    sess_resp = client.post("/api/screening-sessions", json={"candidate_id": candidate["id"]})
    assert sess_resp.status_code == 201
    session_id = sess_resp.json()["id"]

    from app.database import get_db

    db_gen = client.app.dependency_overrides[get_db]()
    db = next(db_gen)
    try:
        session = db.get(ScreeningSession, UUID(session_id))
        session.status = "incomplete"
        session.provider_transcript = (
            "assistant: Are you currently exploring new job opportunities?\n"
            "user: Yes, definitely.\n"
            "assistant: How many years of total professional work experience do you have?\n"
            "user: five years\n"
            "assistant: What is your notice period, and when could you potentially join?\n"
            "user: 15 days\n"
        )
        db.commit()
    finally:
        db_gen.close()

    processed = client.post(f"/api/screening-sessions/{session_id}/process-results")
    assert processed.status_code == 200

    eval_resp = client.get(f"/api/screening-sessions/{session_id}/evaluation")
    assert eval_resp.status_code == 200
    brd = eval_resp.json()["brd_result"]
    assert brd["total_experience"] == 5
    assert brd["notice_period"] == "15 days"
    assert brd["interest_level"] == "interested"
