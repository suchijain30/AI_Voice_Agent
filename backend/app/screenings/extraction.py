"""Deterministic conversion of retrieved provider results into screening answers and advisory evaluation."""

from __future__ import annotations

import re
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ScreeningAnswer, ScreeningSession
from app.screenings.schemas import (
    AdvisoryRecommendation,
    InformationSource,
    InterestLevel,
    ScreeningAnswerUpsert,
    ScreeningEvaluationInput,
    WorkArrangementCompatibility,
)
from app.screenings.service import ScreeningService
from app.screenings.types import ScreeningSessionStatus

_KEY_ALIASES: dict[str, tuple[str, ...]] = {
    "willing_to_continue": ("willing_to_continue", "consent", "willing_to_proceed"),
    "exploring_opportunities": ("exploring_opportunities", "interest", "interest_level", "exploring"),
    "total_experience_years": ("total_experience_years", "total_experience", "experience_years"),
    "relevant_experience_years": ("relevant_experience_years", "relevant_experience"),
    "skills_and_technologies": ("skills_and_technologies", "skills", "technologies", "tech_stack"),
    "current_compensation": ("current_compensation", "current_ctc", "current_salary"),
    "expected_compensation": ("expected_compensation", "expected_ctc", "expected_salary"),
    "notice_period": ("notice_period", "joining_time", "availability_to_join"),
    "location_and_work_arrangement": (
        "location_and_work_arrangement",
        "location",
        "work_arrangement",
        "work_arrangement_preference",
    ),
    "interview_availability": ("interview_availability", "availability", "interview_slots"),
}

_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")
_MONTHS_RE = re.compile(r"(\d+(?:\.\d+)?)\s*months?", re.IGNORECASE)
_NEGATIVE_WORDS = ("no", "not interested", "decline", "declined", "stop", "unsubscribe", "refuse")
_POSITIVE_WORDS = ("yes", "yeah", "sure", "interested", "exploring", "open", "actively")

_WORD_NUMBERS: dict[str, float] = {
    "zero": 0.0,
    "one": 1.0,
    "two": 2.0,
    "three": 3.0,
    "four": 4.0,
    "five": 5.0,
    "six": 6.0,
    "seven": 7.0,
    "eight": 8.0,
    "nine": 9.0,
    "ten": 10.0,
    "eleven": 11.0,
    "twelve": 12.0,
    "thirteen": 13.0,
    "fourteen": 14.0,
    "fifteen": 15.0,
    "sixteen": 16.0,
    "seventeen": 17.0,
    "eighteen": 18.0,
    "nineteen": 19.0,
    "twenty": 20.0,
    "thirty": 30.0,
    "forty": 40.0,
    "fifty": 50.0,
}

# Ordered longest-first so multi-word skills match before single words.
_KNOWN_SKILLS: tuple[tuple[str, str], ...] = (
    ("machine learning", "Machine Learning"),
    ("deep learning", "Deep Learning"),
    ("data science", "Data Science"),
    ("ai engineering", "AI Engineering"),
    ("artificial intelligence", "Artificial Intelligence"),
    ("natural language processing", "Natural Language Processing"),
    ("computer vision", "Computer Vision"),
    ("generative ai", "Generative AI"),
    ("rest api", "REST API"),
    ("node.js", "Node.js"),
    ("scikit-learn", "Scikit-learn"),
    ("postgresql", "PostgreSQL"),
    ("typescript", "TypeScript"),
    ("javascript", "JavaScript"),
    ("kubernetes", "Kubernetes"),
    ("tensorflow", "TensorFlow"),
    ("langchain", "LangChain"),
    ("fastapi", "FastAPI"),
    ("pytorch", "PyTorch"),
    ("mongodb", "MongoDB"),
    ("python", "Python"),
    ("django", "Django"),
    ("docker", "Docker"),
    ("react", "React"),
    ("flask", "Flask"),
    ("mysql", "MySQL"),
    ("pandas", "Pandas"),
    ("numpy", "NumPy"),
    ("linux", "Linux"),
    ("genai", "GenAI"),
    ("azure", "Azure"),
    ("java", "Java"),
    ("rust", "Rust"),
    ("c++", "C++"),
    ("c#", "C#"),
    ("aws", "AWS"),
    ("gcp", "GCP"),
    ("sql", "SQL"),
    ("nlp", "NLP"),
    ("llm", "LLM"),
    ("rag", "RAG"),
    ("git", "Git"),
    ("go", "Go"),
)

_REFUSAL_PHRASES = (
    "no, thank you",
    "no thank you",
    "prefer not to",
    "not comfortable",
    "rather not",
    "won't share",
    "will not share",
    "cannot share",
    "can't share",
    "do not want to share",
    "don't want to share",
    "decline",
)
_DEFERRED_PHRASES = (
    "tell you later",
    "share later",
    "discuss later",
    "let you know later",
    "later",
)
_COMPENSATION_MARKERS = (
    "lpa",
    "lac",
    "lakh",
    "lakhs",
    "ctc",
    "inr",
    "usd",
    "rs",
    "rupee",
    "rupees",
    "thousand",
    "million",
    "per annum",
    "per month",
    "$",
    "₹",
)

_SPEAKER_RE = re.compile(r"^(assistant|agent|ai|interviewer|user|candidate)\s*:\s*(.*)$", re.IGNORECASE)
_NOTICE_DURATION_RE = re.compile(r"\b(\d+\s*(?:days?|weeks?|months?))\b", re.IGNORECASE)
_LOCATION_PREPOSITION_RE = re.compile(
    r"\b(?:currently\s+located\s+in|located\s+in|based\s+in|living\s+in|staying\s+in|from)\s+"
    r"([A-Za-z][A-Za-z\s.-]{1,40}?)(?=\s*(?:,|;|\band\b|\bhybrid\b|\bremote\b|\bonsite\b|\bon-site\b|\boffsite\b|\boffice\b|\bwfh\b|$))",
    re.IGNORECASE,
)


def _extract_float(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        num = float(value)
        return num if 0 <= num <= 80 else None
    if isinstance(value, str):
        months_match = _MONTHS_RE.search(value)
        if months_match and "year" not in value.lower():
            num = round(float(months_match.group(1)) / 12.0, 2)
            return num if 0 <= num <= 80 else None
        match = _NUMBER_RE.search(value)
        if match:
            num = float(match.group(0))
            return num if 0 <= num <= 80 else None
        lowered = value.lower()
        half_match = re.search(
            r"\b(" + "|".join(_WORD_NUMBERS.keys()) + r")\s+and\s+(?:a\s+)?half\b",
            lowered,
        )
        if half_match:
            num = _WORD_NUMBERS[half_match.group(1)] + 0.5
            return num if 0 <= num <= 80 else None
        for word, num in _WORD_NUMBERS.items():
            if re.search(rf"\b{word}\b", lowered):
                return num if 0 <= num <= 80 else None
    return None


def _extract_skills(value: Any) -> list[str]:
    if isinstance(value, list):
        seen: list[str] = []
        for item in value:
            cleaned = str(item).strip()
            if cleaned and cleaned not in seen:
                seen.append(cleaned)
        return seen[:100]
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return []
        if "," in text or ";" in text or "\n" in text:
            parts = [part.strip() for part in re.split(r"[,;\n]+", text) if part.strip()]
            return parts[:100]
        lowered = text.lower()
        found: list[tuple[int, str]] = []
        occupied: list[tuple[int, int]] = []
        for pattern, canonical in _KNOWN_SKILLS:
            regex = re.compile(rf"(?<![a-z0-9]){re.escape(pattern)}(?![a-z0-9])", re.IGNORECASE)
            for match in regex.finditer(lowered):
                start, end = match.span()
                if any(not (end <= o_start or start >= o_end) for o_start, o_end in occupied):
                    continue
                occupied.append((start, end))
                found.append((start, canonical))
                break
        if found:
            found.sort(key=lambda item: item[0])
            return [canonical for _, canonical in found][:100]
        return [text][:100]
    return []


def _infer_source(
    explicit_source: Any,
    text_value: str,
    transcript: str | None,
) -> InformationSource:
    if explicit_source in {"explicit", "inferred"}:
        return explicit_source
    if transcript and text_value and text_value.strip().lower() in transcript.lower():
        return "explicit"
    return "inferred"


def _parse_interest_level(text_value: str | None) -> InterestLevel:
    if not text_value:
        return "not_asked"
    lowered = text_value.lower()
    if any(re.search(rf"\b{re.escape(word)}\b", lowered) for word in _NEGATIVE_WORDS):
        return "not_interested"
    if any(re.search(rf"\b{re.escape(word)}\b", lowered) for word in _POSITIVE_WORDS):
        return "interested"
    return "uncertain"


def _parse_work_compatibility(text_value: str | None) -> WorkArrangementCompatibility | None:
    if not text_value:
        return None
    lowered = text_value.lower()
    if "not compatible" in lowered or "incompatible" in lowered:
        return "not_compatible"
    if any(
        word in lowered
        for word in ("remote", "hybrid", "onsite", "on-site", "offsite", "office", "bengaluru", "bangalore", "relocat")
    ):
        return "compatible"
    return "unclear"


def _split_location_and_arrangement(text_value: str | None) -> tuple[str | None, str | None]:
    """Separate geographic location from work arrangement preference when possible."""
    if not text_value:
        return None, None
    cleaned = text_value.strip().rstrip(".")
    lowered = cleaned.lower()

    arrangements: list[str] = []
    if "hybrid" in lowered:
        arrangements.append("Hybrid")
    if "remote" in lowered or "work from home" in lowered or "wfh" in lowered:
        arrangements.append("Remote")
    if any(token in lowered for token in ("onsite", "on-site", "offsite", "office")):
        arrangements.append("office" if arrangements else "Onsite / office")
    arrangement_str = " / ".join(arrangements) if arrangements else None

    location_str: str | None = None
    loc_match = _LOCATION_PREPOSITION_RE.search(cleaned)
    if loc_match:
        candidate_loc = loc_match.group(1).strip(" ,.-")
        if candidate_loc:
            location_str = candidate_loc
    elif "," in cleaned:
        first_part = cleaned.split(",", 1)[0].strip()
        if first_part and not any(w in first_part.lower() for w in ("hybrid", "remote", "onsite", "on-site", "office")):
            location_str = first_part
    elif arrangement_str is None:
        location_str = cleaned

    return location_str, arrangement_str


def _normalize_notice_period(text_value: str | None) -> str | None:
    if not text_value:
        return None
    cleaned = text_value.strip()
    match = _NOTICE_DURATION_RE.search(cleaned)
    if match:
        return re.sub(r"\s+", " ", match.group(1).strip())
    if "immediate" in cleaned.lower():
        return "Immediate"
    return cleaned


def _normalize_interview_availability(text_value: str | None) -> str | None:
    if not text_value:
        return None
    cleaned = text_value.strip().rstrip(".")
    lowered = cleaned.lower()
    if "tomorrow" in lowered and ("day after" in lowered or "after day tomorrow" in lowered):
        return "Tomorrow or the day after"
    return cleaned


def _classify_compensation_response(text_value: str | None) -> tuple[str | None, str | None]:
    """Return (normalized_compensation_or_None, missing_reason_or_None)."""
    if not text_value or not text_value.strip():
        return None, None
    cleaned = text_value.strip()
    lowered = cleaned.lower()
    if any(phrase in lowered for phrase in _REFUSAL_PHRASES) or lowered in {"no", "no."}:
        return None, "declined to disclose"
    if any(phrase in lowered for phrase in _DEFERRED_PHRASES):
        return None, "deferred by candidate"
    has_digit = bool(_NUMBER_RE.search(cleaned))
    has_marker = any(marker in lowered for marker in _COMPENSATION_MARKERS)
    if has_digit or has_marker:
        return cleaned, None
    return None, "not clearly provided"


def _parse_transcript_turns(transcript: str) -> list[tuple[str, str]]:
    turns: list[tuple[str, str]] = []
    for raw_line in transcript.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        match = _SPEAKER_RE.match(line)
        if match:
            raw_speaker = match.group(1).lower()
            speaker = "assistant" if raw_speaker in {"assistant", "agent", "ai", "interviewer"} else "user"
            text = match.group(2).strip()
        elif turns:
            speaker = turns[-1][0]
            text = line
        else:
            continue
        if not text:
            continue
        if turns and turns[-1][0] == speaker:
            turns[-1] = (speaker, f"{turns[-1][1]} {text}".strip())
        else:
            turns.append((speaker, text))
    return turns


def _classify_assistant_question(assistant_text: str) -> str | None:
    question_sentences = [s for s in re.split(r"(?<=[.!?])\s+", assistant_text.strip()) if "?" in s]
    target = " ".join(question_sentences) if question_sentences else assistant_text
    lowered = target.lower()
    if any(p in lowered for p in ("good time to speak", "willing to continue", "good time to talk", "short screening")):
        return "willing_to_continue"
    if any(p in lowered for p in ("exploring new job", "exploring opportunities", "looking for a new")):
        return "exploring_opportunities"
    if any(p in lowered for p in ("how much of that is relevant", "relevant experience", "relevant to the")):
        return "relevant_experience_years"
    if any(p in lowered for p in ("total professional work experience", "total experience", "years of total")):
        return "total_experience_years"
    if any(p in lowered for p in ("which skills", "skills or technologies", "tech stack")):
        return "skills_and_technologies"
    if any(p in lowered for p in ("current compensation", "current salary", "current ctc", "present salary")):
        return "current_compensation"
    if any(p in lowered for p in ("expecting for your next role", "expected compensation", "expected salary", "expected ctc", "compensation range")):
        return "expected_compensation"
    if any(p in lowered for p in ("notice period", "when could you potentially join", "how soon can you join")):
        return "notice_period"
    if any(p in lowered for p in ("currently located", "where are you located", "work arrangement")):
        return "location_and_work_arrangement"
    if any(p in lowered for p in ("follow-up interview", "available for an interview", "interview availability")):
        return "interview_availability"
    return None


def _extract_answers_from_transcript(
    transcript: str,
) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
    """Parse conversational transcript into structured answer payloads and missing reasons."""
    turns = _parse_transcript_turns(transcript)
    parsed: dict[str, dict[str, Any]] = {}
    missing_reasons: dict[str, str] = {}

    for idx, (speaker, text) in enumerate(turns):
        if speaker != "assistant":
            continue
        q_key = _classify_assistant_question(text)
        if not q_key:
            continue
        if idx + 1 >= len(turns) or turns[idx + 1][0] != "user":
            continue
        user_reply = turns[idx + 1][1].strip()
        if not user_reply:
            continue

        if q_key in parsed and "?" not in text:
            continue

        if q_key == "skills_and_technologies" and q_key in parsed:
            continue

        if q_key in {"total_experience_years", "relevant_experience_years"}:
            num = _extract_float(user_reply)
            if num is None:
                continue
            parsed[q_key] = {
                "original_response": user_reply,
                "normalized_value": int(num) if num.is_integer() else num,
                "source": "explicit",
                "is_missing": False,
            }
        elif q_key == "skills_and_technologies":
            skills = _extract_skills(user_reply)
            if not skills:
                continue
            parsed[q_key] = {
                "original_response": ", ".join(skills),
                "normalized_value": skills,
                "source": "explicit",
                "is_missing": False,
            }
        elif q_key in {"current_compensation", "expected_compensation"}:
            comp_val, reason = _classify_compensation_response(user_reply)
            if comp_val is not None:
                missing_reasons.pop(q_key, None)
                parsed[q_key] = {
                    "original_response": comp_val,
                    "normalized_value": comp_val,
                    "source": "explicit",
                    "is_missing": False,
                }
            elif reason:
                missing_reasons[q_key] = reason
                parsed[q_key] = {"is_missing": True}
        elif q_key == "notice_period":
            normalized_notice = _normalize_notice_period(user_reply)
            parsed[q_key] = {
                "original_response": normalized_notice,
                "normalized_value": normalized_notice,
                "source": "explicit",
                "is_missing": False,
            }
        elif q_key == "interview_availability":
            normalized_avail = _normalize_interview_availability(user_reply)
            parsed[q_key] = {
                "original_response": normalized_avail,
                "normalized_value": normalized_avail,
                "source": "explicit" if normalized_avail.lower() in transcript.lower() else "inferred",
                "is_missing": False,
            }
        else:
            parsed[q_key] = {
                "original_response": user_reply,
                "normalized_value": user_reply,
                "source": "explicit",
                "is_missing": False,
            }

    return parsed, missing_reasons


def _extract_provider_summary(session: ScreeningSession, extracted_dict: dict[str, Any]) -> str:
    summary = (session.provider_summary or "").strip()
    if summary:
        return summary
    general = extracted_dict.get("General")
    if isinstance(general, dict):
        call_summary = general.get("Call Summary")
        if isinstance(call_summary, dict):
            subjective = call_summary.get("subjective")
            if isinstance(subjective, str) and subjective.strip():
                return subjective.strip()
    return ""


class ScreeningResultProcessor:
    """Converts persisted provider transcript/summary/extracted_data into structured screening models."""

    def __init__(self, db: Session):
        self.db = db
        self.screening_service = ScreeningService(db)

    def process_provider_results(self, session_id: UUID) -> bool:
        """Process stored provider results for a screening session.

        Returns True if results were available and processed, False if no provider
        transcript, summary, or extracted data is present yet.
        """
        session = self.db.get(ScreeningSession, session_id)
        if session is None:
            return False

        has_provider_data = any(
            value is not None
            for value in (session.provider_transcript, session.provider_summary, session.provider_extracted_data)
        )
        if not has_provider_data:
            return False

        if session.status == ScreeningSessionStatus.CREATED.value:
            self.screening_service.update_status(session_id, ScreeningSessionStatus.IN_PROGRESS)
            session = self.db.get(ScreeningSession, session_id)

        existing_answers = list(
            self.db.scalars(
                select(ScreeningAnswer).where(ScreeningAnswer.session_id == session_id)
            ).all()
        )
        can_edit_answers = session.status in {
            ScreeningSessionStatus.CREATED.value,
            ScreeningSessionStatus.IN_PROGRESS.value,
        }
        can_backfill_empty_incomplete = (
            session.status == ScreeningSessionStatus.INCOMPLETE.value and not existing_answers
        )
        extracted_dict = session.provider_extracted_data if isinstance(session.provider_extracted_data, dict) else {}

        transcript_answers: dict[str, dict[str, Any]] = {}
        missing_reasons: dict[str, str] = {}
        if session.provider_transcript:
            transcript_answers, missing_reasons = _extract_answers_from_transcript(session.provider_transcript)

        merged_data = dict(transcript_answers)
        merged_data.update(extracted_dict)

        if (can_edit_answers or can_backfill_empty_incomplete) and merged_data:
            self._persist_answers_from_extracted_data(
                session,
                merged_data,
                allow_direct_write=can_backfill_empty_incomplete,
            )

        answers = list(
            self.db.scalars(
                select(ScreeningAnswer).where(ScreeningAnswer.session_id == session_id)
            ).all()
        )
        answer_map = {answer.question_key: answer for answer in answers}

        if can_edit_answers:
            next_status = self._determine_next_status(session, answer_map)
            self.screening_service.update_status(session_id, next_status)

        evaluation_input = self._build_evaluation_input(
            session,
            answer_map,
            extracted_dict,
            missing_reasons=missing_reasons,
        )
        self.screening_service.save_evaluation(session_id, evaluation_input)
        return True

    def _persist_answers_from_extracted_data(
        self,
        session: ScreeningSession,
        extracted_dict: dict[str, Any],
        *,
        allow_direct_write: bool = False,
    ) -> None:
        lowered_lookup = {str(k).strip().lower(): v for k, v in extracted_dict.items()}
        for question in session.question_config:
            q_key = question["question_key"]
            aliases = _KEY_ALIASES.get(q_key, (q_key,))
            raw_entry = None
            for alias in aliases:
                if alias in lowered_lookup:
                    raw_entry = lowered_lookup[alias]
                    break
            if raw_entry is None:
                continue

            if isinstance(raw_entry, dict):
                value = raw_entry.get("value", raw_entry.get("normalized_value"))
                orig = raw_entry.get("original_response")
                if orig is None and value is not None:
                    orig = ", ".join(str(v) for v in value) if isinstance(value, list) else str(value)
                source = _infer_source(raw_entry.get("source"), str(orig or ""), session.provider_transcript)
                confidence = raw_entry.get("confidence")
                is_missing = bool(raw_entry.get("is_missing")) or orig is None or not str(orig).strip()
            else:
                orig = ", ".join(str(v) for v in raw_entry) if isinstance(raw_entry, list) else str(raw_entry)
                value = raw_entry
                source = _infer_source(None, orig, session.provider_transcript)
                confidence = None
                is_missing = not orig.strip()

            if is_missing:
                payload = ScreeningAnswerUpsert(is_missing=True)
            else:
                payload = ScreeningAnswerUpsert(
                    original_response=str(orig).strip(),
                    normalized_value=value,
                    information_source=source,
                    confidence=float(confidence) if isinstance(confidence, (int, float)) else None,
                    is_missing=False,
                )

            if allow_direct_write:
                answer = self.db.scalar(
                    select(ScreeningAnswer).where(
                        ScreeningAnswer.session_id == session.id,
                        ScreeningAnswer.question_key == q_key,
                    )
                )
                if answer is None:
                    answer = ScreeningAnswer(session_id=session.id, question_key=q_key)
                    self.db.add(answer)
                answer.original_response = payload.original_response
                answer.normalized_value = payload.normalized_value
                answer.information_source = payload.information_source
                answer.confidence = payload.confidence
                answer.is_missing = payload.is_missing
                self.db.commit()
            else:
                self.screening_service.save_answer(session.id, q_key, payload)

    def _determine_next_status(
        self,
        session: ScreeningSession,
        answer_map: dict[str, ScreeningAnswer],
    ) -> ScreeningSessionStatus:
        consent = answer_map.get("willing_to_continue")
        if consent is not None and not consent.is_missing and consent.original_response:
            if any(re.search(rf"\b{re.escape(word)}\b", consent.original_response.lower()) for word in _NEGATIVE_WORDS):
                return ScreeningSessionStatus.DECLINED

        required_keys = {item["question_key"] for item in session.question_config if item["required"]}
        answered_keys = {key for key, ans in answer_map.items() if not ans.is_missing}
        if required_keys <= answered_keys:
            return ScreeningSessionStatus.COMPLETED
        return ScreeningSessionStatus.INCOMPLETE

    def _build_evaluation_input(
        self,
        session: ScreeningSession,
        answer_map: dict[str, ScreeningAnswer],
        extracted_dict: dict[str, Any],
        *,
        missing_reasons: dict[str, str] | None = None,
    ) -> ScreeningEvaluationInput:
        field_sources: dict[str, InformationSource] = {}
        reasons = missing_reasons or {}

        def answer_text(key: str) -> tuple[str | None, InformationSource | None]:
            ans = answer_map.get(key)
            if ans is None or ans.is_missing or not ans.original_response:
                return None, None
            src: InformationSource = "explicit" if ans.information_source == "explicit" else "inferred"
            return ans.original_response, src

        total_raw, total_src = answer_text("total_experience_years")
        total_exp = _extract_float(
            answer_map["total_experience_years"].normalized_value
            if "total_experience_years" in answer_map and not answer_map["total_experience_years"].is_missing
            else total_raw
        )
        if total_exp is not None and total_src:
            field_sources["total_experience_years"] = total_src

        rel_raw, rel_src = answer_text("relevant_experience_years")
        rel_exp = _extract_float(
            answer_map["relevant_experience_years"].normalized_value
            if "relevant_experience_years" in answer_map and not answer_map["relevant_experience_years"].is_missing
            else rel_raw
        )
        if rel_exp is not None and total_exp is not None and rel_exp > total_exp:
            rel_exp = total_exp
        if rel_exp is not None and rel_src:
            field_sources["relevant_experience_years"] = rel_src

        skills_raw, skills_src = answer_text("skills_and_technologies")
        skills_val = (
            answer_map["skills_and_technologies"].normalized_value
            if "skills_and_technologies" in answer_map and not answer_map["skills_and_technologies"].is_missing
            else skills_raw
        )
        skills = _extract_skills(skills_val)
        if skills and skills_src:
            field_sources["skills"] = skills_src

        curr_comp, curr_src = answer_text("current_compensation")
        if curr_comp and curr_src:
            field_sources["current_compensation"] = curr_src

        exp_comp, exp_src = answer_text("expected_compensation")
        if exp_comp and exp_src:
            field_sources["expected_compensation"] = exp_src

        notice_raw, notice_src = answer_text("notice_period")
        notice = _normalize_notice_period(notice_raw)
        if notice and notice_src:
            field_sources["notice_period"] = notice_src

        loc_pref, loc_src = answer_text("location_and_work_arrangement")
        loc_only, work_arrangement = _split_location_and_arrangement(loc_pref)
        work_compat = _parse_work_compatibility(loc_pref)
        if loc_only and loc_src:
            field_sources["location"] = loc_src
        if work_arrangement and loc_src:
            field_sources["work_arrangement_preference"] = "inferred" if loc_only else loc_src
        if work_compat is not None and loc_src:
            field_sources["work_arrangement_compatibility"] = "inferred"

        interest_raw, interest_src = answer_text("exploring_opportunities")
        interest_level = _parse_interest_level(interest_raw)
        if interest_level != "not_asked" and interest_src:
            field_sources["interest_level"] = "inferred" if interest_src == "inferred" else "explicit"

        avail_raw, avail_src = answer_text("interview_availability")
        avail = _normalize_interview_availability(avail_raw)
        if avail and avail_src:
            field_sources["interview_availability"] = avail_src

        missing_information: list[str] = []
        for question in session.question_config:
            q_key = question["question_key"]
            ans = answer_map.get(q_key)
            if ans is None or ans.is_missing:
                label = q_key.replace("_", " ")
                reason = reasons.get(q_key)
                if reason and question["required"]:
                    missing_information.append(f"{label} (required; {reason})")
                elif reason:
                    missing_information.append(f"{label} ({reason})")
                elif question["required"]:
                    missing_information.append(f"{label} (required)")
                else:
                    missing_information.append(label)

        required_missing = [
            item["question_key"]
            for item in session.question_config
            if item["required"] and (item["question_key"] not in answer_map or answer_map[item["question_key"]].is_missing)
        ]

        if session.status == ScreeningSessionStatus.DECLINED.value or interest_level == "not_interested":
            recommendation: AdvisoryRecommendation = "no_recommendation"
            reason = "Candidate declined to proceed or indicated they are not currently interested."
            next_action = "Close screening or confirm candidate preference manually before any follow-up."
        elif not required_missing and answer_map:
            recommendation = "proceed_to_human_review"
            reason = "All required screening questions have recorded responses from the completed call."
            next_action = "Recruiter to review transcript, verify compensation/notice details, and decide on interview."
        elif answer_map or extracted_dict:
            recommendation = "request_more_information"
            reason = f"Completed call left {len(required_missing)} required screening item(s) unanswered."
            next_action = "Review transcript and follow up with candidate on missing required details."
        else:
            recommendation = "request_more_information"
            reason = "Call transcript/summary was retrieved, but structured answers have not been extracted yet."
            next_action = "Review the raw transcript and record screening answers manually."

        summary = _extract_provider_summary(session, extracted_dict)
        if not summary:
            answered_count = sum(1 for ans in answer_map.values() if not ans.is_missing)
            summary = (
                f"Call completed with {answered_count} recorded answer(s) and "
                f"{len(required_missing)} missing required item(s). "
                "Advisory summary generated from retrieved provider data."
            )

        return ScreeningEvaluationInput(
            total_experience_years=total_exp,
            relevant_experience_years=rel_exp,
            skills=skills,
            current_compensation=curr_comp,
            expected_compensation=exp_comp,
            notice_period=notice,
            location=loc_only,
            work_arrangement_preference=work_arrangement,
            work_arrangement_compatibility=work_compat,
            interest_level=interest_level,
            interview_availability=avail,
            field_sources=field_sources,
            missing_information=missing_information,
            screening_summary=summary,
            advisory_recommendation=recommendation,
            recommendation_reason=f"{reason} (Advisory only; recruiter makes the final decision.)",
            suggested_next_action=next_action,
        )
