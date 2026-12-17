"""Report-aware streaming chat; no model inference on the prediction API path."""
import json
from datetime import datetime, timedelta, timezone

import httpx
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import SessionLocal, get_db
from app.core.models import ChatMessage, ChatSession, Prediction, User
from app.core.security import current_user
from app.features.predictions.routes import paid_owned_report
from .service import DISCLAIMER, metadata, prompt_messages, safe_segment, sse

router = APIRouter(prefix='/chat', tags=['Report AI Assistant'])
settings = get_settings()
MAX_QUESTIONS_DAY = 20
MAX_QUESTIONS_MINUTE = 3
MAX_HISTORY = 50


class SessionRequest(BaseModel):
    prediction_id: str = Field(min_length=1, max_length=40)


class QuestionRequest(BaseModel):
    question: str = Field(min_length=3, max_length=1000)


def own_session(session_id: str, user: User, db: Session):
    if user.role != 'student':
        raise HTTPException(403, 'Student account required')
    session = db.scalar(select(ChatSession).where(ChatSession.id == session_id,
                                               ChatSession.user_id == user.id))
    if session is None:
        raise HTTPException(404, 'Chat session not found')
    prediction = paid_owned_report(session.prediction_id, user, db)
    return session, prediction


@router.post('/sessions', status_code=201)
def create_session(body: SessionRequest, db: Session = Depends(get_db),
                   user: User = Depends(current_user)):
    prediction = paid_owned_report(body.prediction_id, user, db)
    existing = db.scalar(select(ChatSession).where(ChatSession.user_id == user.id,
                                                    ChatSession.prediction_id == prediction.id))
    if existing:
        return {'id': existing.id, 'prediction_id': prediction.id,
                'limit_per_day': MAX_QUESTIONS_DAY}
    session = ChatSession(user_id=user.id, prediction_id=prediction.id)
    db.add(session)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        session = db.scalar(select(ChatSession).where(ChatSession.user_id == user.id,
                                                       ChatSession.prediction_id == prediction.id))
        if not session:
            raise
    return {'id': session.id, 'prediction_id': prediction.id,
            'limit_per_day': MAX_QUESTIONS_DAY}


@router.get('/{session_id}/history')
def history(session_id: str, db: Session = Depends(get_db),
            user: User = Depends(current_user)):
    session, prediction = own_session(session_id, user, db)
    rows = db.scalars(select(ChatMessage).where(ChatMessage.session_id == session.id,
                                                 ChatMessage.status == 'completed')
                      .order_by(ChatMessage.created_at.desc(), ChatMessage.id.desc())
                      .limit(MAX_HISTORY)).all()
    today = datetime.now(timezone.utc) - timedelta(hours=24)
    used = db.scalar(select(func.count()).select_from(ChatMessage)
                     .where(ChatMessage.session_id == session.id,
                            ChatMessage.role == 'user',
                            ChatMessage.status != 'failed', ChatMessage.created_at >= today)) or 0
    return {'session_id': session.id,
            'messages': [{'id': m.id, 'role': m.role, 'content': m.content,
                          'created_at': m.created_at.isoformat()} for m in reversed(rows)],
            'used_today': used, 'limit_per_day': MAX_QUESTIONS_DAY,
            'report_context': metadata(prediction)}


def _complete_message(message_id: str, answer: str | None):
    # Independent unit of work: the HTTP request DB session may have closed.
    with SessionLocal() as db:
        message = db.get(ChatMessage, message_id)
        if not message:
            return
        message.status = 'completed' if answer else 'failed'
        if answer:
            db.add(ChatMessage(session_id=message.session_id, role='assistant',
                               content=answer[:8000], status='completed'))
        db.commit()


def _is_fit_label_explainer(question: str) -> bool:
    q = ' '.join(question.casefold().split())

    explanation_words = (
        'mean',
        'meaning',
        'explain',
        'understand',
        'interpret',
        'difference',
        'label',
        'labels',
    )

    canonical_hits = sum(
        term in q
        for term in ('safer', 'target', 'reach')
    )

    if canonical_hits >= 2 and any(
        word in q for word in explanation_words
    ):
        return True

    if 'fit' in q and any(
        word in q for word in explanation_words
    ):
        return True

    if 'historical cutoff fit' in q:
        return True

    return False


def _fit_label_answer(report_meta: dict) -> str:
    parts = []

    if report_meta.get('is_demo'):
        parts.append(
            'This report uses synthetic demonstration data, so use these '
            'labels only to understand how Namma College works.'
        )

    parts.extend([
        (
            'Safer: a historically stronger fit based on matching past '
            'cutoff evidence.'
        ),
        (
            'Target: historically closer to the cutoff, so treat it as '
            'a balanced planning option.'
        ),
        (
            'Reach: historically more ambitious, but still useful when '
            'you genuinely prefer that college or branch.'
        ),
        (
            'Verify: order counselling choices by your genuine preference, '
            'not by the Safer, Target or Reach label. Check official KEA '
            'or COMEDK eligibility, category, seat matrix, counselling '
            'rules and allotment information before making a final decision.'
        ),
        'Admission is not guaranteed.',
    ])

    return '\n\n'.join(parts)


def _stream_static(
    message_id: str,
    report_meta: dict,
    answer: str,
):
    yield sse('meta', report_meta)
    yield sse('delta', {'text': answer})

    _complete_message(
        message_id,
        answer,
    )

    yield sse(
        'done',
        {'disclaimer': DISCLAIMER},
    )

def _stream(session_id: str, message_id: str, messages: list, report_meta: dict):
    yield sse('meta', report_meta)
    completed = False
    segments = []
    emitted = set()
    buffer = ''
    try:
        # All Ollama traffic remains on the Docker-internal network; no public model port.
        with httpx.Client(timeout=httpx.Timeout(130.0, connect=5.0, read=120.0)) as client:
            with client.stream('POST', settings.ollama_url.rstrip('/') + '/api/chat',
                json={'model': settings.qwen_model, 'messages': messages, 'stream': True,
                      'think': False, 'keep_alive': '30m',
                      'options': {'temperature': 0.1, 'num_predict': 180,
                                  'num_ctx': 4096, 'repeat_penalty': 1.12,
                                  'repeat_last_n': 128}}) as res:
                res.raise_for_status()
                for line in res.iter_lines():
                    if not line:
                        continue
                    obj = json.loads(line)
                    piece = (obj.get('message') or {}).get('content') or ''
                    buffer += str(piece)
                    if len(buffer) > 9000:
                        raise ValueError('Model exceeded maximum output length')
                    # Sentence/paragraph streaming instead of releasing unreviewed tokens.
                    while True:
                        split_at = next((i+1 for i,c in enumerate(buffer) if c in '.!?\n'), None)
                        if split_at is None:
                            break
                        candidate, buffer = buffer[:split_at], buffer[split_at:]
                        safe = safe_segment(candidate)
                        key = ' '.join(safe.split()).casefold()
                        if safe.strip() and key not in emitted:
                            emitted.add(key)
                            segments.append(safe)
                            yield sse('delta', {'text': safe})
                    if obj.get('done'):
                        break
        if buffer.strip():
            safe = safe_segment(buffer)
            key = ' '.join(safe.split()).casefold()
            if safe.strip() and key not in emitted:
                emitted.add(key)
                segments.append(safe)
                yield sse('delta', {'text': safe})
        answer = ''.join(segments).strip()
        if not answer:
            answer = ('I do not have enough verified information to answer that from this '
                      'report. Please check the sources and official KEA/COMEDK notices.')
            yield sse('delta', {'text': answer})
        answer = answer[:8000]
        _complete_message(message_id, answer)
        completed = True
        yield sse('done', {'disclaimer': DISCLAIMER})
    except (httpx.HTTPError, ValueError, KeyError, TypeError, json.JSONDecodeError):
        yield sse('error', {'message': 'AI service is unavailable or returned an invalid response. '
                                      'Your purchased report is still available; please retry later.'})
    finally:
        if not completed:
            _complete_message(message_id, None)


@router.post('/{session_id}/messages/stream')
def send_message(session_id: str, body: QuestionRequest, db: Session = Depends(get_db),
                 user: User = Depends(current_user)):
    # Serialize requests on the report row; concurrent requests cannot bypass quotas.
    session, report = own_session(session_id, user, db)
    report = paid_owned_report(report.id, user, db, lock=True)
    now = datetime.now(timezone.utc)
    def utc(value):
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
    recent = db.scalars(select(ChatMessage).where(ChatMessage.session_id == session.id,
                                                  ChatMessage.role == 'user',
                                                  ChatMessage.created_at >= now-timedelta(hours=24))
                        .order_by(ChatMessage.created_at.desc())).all()
    if any(m.status == 'pending' and utc(m.created_at) >= now-timedelta(minutes=3) for m in recent):
        raise HTTPException(409, 'Another question is still being processed')
    if sum(m.status != 'failed' for m in recent) >= MAX_QUESTIONS_DAY:
        raise HTTPException(429, 'Daily chat limit reached. Return tomorrow; your report remains accessible.')
    if sum(utc(m.created_at) >= now-timedelta(minutes=1) for m in recent) >= MAX_QUESTIONS_MINUTE:
        raise HTTPException(429, 'Too many questions. Please retry in a minute.')
    previous = db.scalars(select(ChatMessage).where(ChatMessage.session_id == session.id,
                                                   ChatMessage.status == 'completed')
                          .order_by(ChatMessage.created_at.desc(), ChatMessage.id.desc())
                          .limit(8)).all()
    question = body.question.strip()
    if len(question) < 3:
        raise HTTPException(422, 'Question must contain at least 3 characters')
    meta = metadata(report)

    deterministic_answer = (
        _fit_label_answer(meta)
        if _is_fit_label_explainer(question)
        else None
    )

    if (
        deterministic_answer is None
        and not settings.ollama_url
    ):
        raise HTTPException(
            503,
            'AI assistant is not enabled. Reports remain available.',
        )

    prompt = (
        None
        if deterministic_answer is not None
        else prompt_messages(
            report,
            reversed(previous),
            question,
        )
    )

    incoming = ChatMessage(
        session_id=session.id,
        role='user',
        status='pending',
        content=question,
    )

    db.add(incoming)
    db.commit()

    if deterministic_answer is not None:
        stream = _stream_static(
            incoming.id,
            meta,
            deterministic_answer,
        )
    else:
        stream = _stream(
            session.id,
            incoming.id,
            prompt,
            meta,
        )

    return StreamingResponse(
        stream,
        media_type='text/event-stream',
        headers={
            'Cache-Control': 'no-store, no-cache',
            'X-Accel-Buffering': 'no',
            'X-Content-Type-Options': 'nosniff',
        },
    )
