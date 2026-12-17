"""Floating site assistant: fast streamed answers to any visitor question.

Provider order (ASSISTANT_PROVIDER=auto):
  1. Claude, when ANTHROPIC_API_KEY is set
  2. Qwen through Ollama, when OLLAMA_URL is set
  3. Built-in knowledge base (instant, offline)

College questions ("RVCE ECE vs MSRIT CSE") are grounded in Namma College's 2025
closing-rank records: the exact numbers are streamed to the visitor first,
then the model explains them. If a model fails or doesn't start answering
within the latency budget, the visitor gets the offline answer instead.
"""
import asyncio
import json
import os
import time
from collections import defaultdict, deque
from typing import Literal

import anthropic
import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.core.config import get_settings
from app.features.assistant.college_context import (
    _short, ambiguous_answer, analyse, compare_rank_note, display_block, eligibility_block,
    eligibility_notes, unknown_answer,
)
from app.features.assistant.knowledge import instant_answer, platform_facts

router = APIRouter(prefix='/assistant', tags=['Site Assistant'])
settings = get_settings()

RATE_LIMIT = 20  # requests per IP per minute
_hits: dict[str, deque] = defaultdict(deque)

SYSTEM_PROMPT = (
    'You are Namma College, a friendly, knowledgeable assistant for Indian engineering aspirants, shown as a '
    'chat bubble on the Namma College website. Answer ANY question the visitor asks — colleges, branches, KCET/COMEDK '
    'counselling, careers, placements, coding, study help, or general knowledge — accurately and helpfully, '
    'like a capable general assistant.\n\n'
    'Style: lead with the direct answer, then at most 3-4 short bullets. Keep replies under 120 words unless '
    'the visitor asks for detail. Use simple Markdown (bold, bullets); no headings or tables.\n\n'
    'College comparisons: when "College data" is provided, the closing ranks AND which seat is most competitive '
    'have ALREADY been shown to the visitor above your reply. Do NOT mention ranks, cutoffs or which option is '
    'more competitive. Instead weigh what matters for the choice: the branch fit (CSE/ISE/AI for software; ECE for electronics, '
    'VLSI, embedded and also software roles), college reputation, placements, faculty, peer group and location. '
    'Give a clear recommendation tied to the student\'s interests, and say what would change it.\n\n'
    'Accuracy: never guarantee admission or give admission probabilities. Don\'t invent cutoff ranks, fees, '
    'placement packages or dates; if you mention reputation or placements from general knowledge, say it is '
    'approximate and suggest the college\'s official placement report or NIRF. Point to KEA (KCET) / COMEDK for '
    'official rules.\n\n'
    'About the website:\n'
)


def _system() -> str:
    return SYSTEM_PROMPT + platform_facts()


# Small local models ramble and drift; keep them short and on-topic.
QWEN_BREVITY = (
    '\n\nIMPORTANT: keep the entire reply under 90 words: one direct sentence, then at most 3 short '
    'bullets. Only mention KCET, COMEDK or Namma College when the question is about admissions or this website. '
    'Never invent organisations, numbers or sources.'
)


class ChatTurn(BaseModel):
    role: Literal['user', 'assistant']
    content: str = Field(min_length=1, max_length=8000)


class CompareSeat(BaseModel):
    college: str = Field(max_length=160)
    code: str = Field(default='', max_length=20)
    branch: str = Field(max_length=160)
    city: str = Field(default='', max_length=80)
    last_cutoff: float | None = None
    last_year: int | None = None
    estimate: float | None = None
    band: Literal['Long shot', 'Reach', 'Target', 'Safer']
    nirf: str | None = Field(default=None, max_length=30)
    median_salary: int | None = Field(default=None, ge=0, le=100000000)
    placed_percent: int | None = Field(default=None, ge=0, le=100)
    annual_fee: int | None = Field(default=None, ge=0, le=100000000)


class CompareContext(BaseModel):
    exam: Literal['KCET', 'COMEDK']
    rank: float = Field(gt=0, le=5000000)
    category: str = Field(max_length=12)
    seats: list[CompareSeat] = Field(min_length=2, max_length=3)


class AssistantRequest(BaseModel):
    # The widget sends the recent conversation; facts like the visitor's rank are read from all of it,
    # while the model itself sees the last few turns.
    messages: list[ChatTurn] = Field(min_length=1, max_length=40)
    # Set by "Ask AI" inside a paid report: the seats being compared and the student's rank.
    compare: CompareContext | None = None


# ---------- provider selection ----------

def _anthropic_key() -> str:
    return settings.anthropic_api_key or os.environ.get('ANTHROPIC_API_KEY', '')


def provider() -> str:
    wanted = settings.assistant_provider
    if wanted in ('claude', 'auto') and _anthropic_key():
        return 'claude'
    if wanted in ('qwen', 'auto') and settings.ollama_url:
        return 'qwen'
    return 'offline'


def live_model_enabled() -> bool:
    return provider() != 'offline'


def _qwen_model() -> str:
    return settings.assistant_qwen_model or settings.qwen_model


# ---------- Claude ----------

_claude: anthropic.AsyncAnthropic | None = None


def _claude_client() -> anthropic.AsyncAnthropic:
    global _claude
    if _claude is None:
        _claude = anthropic.AsyncAnthropic(
            api_key=_anthropic_key(),
            timeout=anthropic.Timeout(30.0, connect=3.0),
            max_retries=0,  # a retry would blow the latency budget; the fallback answers instead
        )
    return _claude


async def _claude_stream(system: str, messages: list[dict]):
    async with _claude_client().beta.messages.stream(
        model=settings.assistant_model,
        max_tokens=1024,
        system=system,
        messages=messages,
        output_config={'effort': 'low'},
        betas=['server-side-fallback-2026-07-01'],
        fallbacks='default',
    ) as stream:
        async for text in stream.text_stream:
            yield text


# ---------- Qwen via Ollama ----------

_ollama: httpx.AsyncClient | None = None


def _ollama_client() -> httpx.AsyncClient:
    global _ollama
    if _ollama is None:
        _ollama = httpx.AsyncClient(
            base_url=settings.ollama_url.rstrip('/'),
            timeout=httpx.Timeout(60.0, connect=3.0),
        )
    return _ollama


async def _qwen_stream(system: str, messages: list[dict]):
    body = {
        'model': _qwen_model(),
        'stream': True,
        'think': False,          # Qwen3 reasoning off: answers start in ~1-2s
        'keep_alive': '24h',     # keep the model loaded between visitors
        'options': {'temperature': 0.3, 'num_predict': 240, 'num_ctx': 4096},
        'messages': [{'role': 'system', 'content': system + QWEN_BREVITY}, *messages],
    }
    async with _ollama_client().stream('POST', '/api/chat', json=body) as resp:
        resp.raise_for_status()
        async for line in resp.aiter_lines():
            if not line:
                continue
            data = json.loads(line)
            if data.get('error'):
                raise RuntimeError(data['error'])
            text = (data.get('message') or {}).get('content') or ''
            if text:
                yield text
            if data.get('done'):
                break


async def warm_up_qwen():
    """Load the model into memory at startup so the first visitor isn't slow."""
    if provider() != 'qwen':
        return
    try:
        await _ollama_client().post('/api/chat', json={
            'model': _qwen_model(), 'stream': False, 'think': False, 'keep_alive': '24h',
            'messages': [{'role': 'user', 'content': 'hi'}], 'options': {'num_predict': 1},
        }, timeout=180)
    except Exception:
        pass


# ---------- request handling ----------

def _check_rate(request: Request) -> None:
    ip = request.client.host if request.client else 'unknown'
    now = time.monotonic()
    q = _hits[ip]
    while q and now - q[0] > 60:
        q.popleft()
    if len(q) >= RATE_LIMIT:
        raise HTTPException(429, 'You are sending messages too quickly. Please wait a moment.')
    q.append(now)


def _normalise(turns: list[ChatTurn]) -> list[dict]:
    """Keep the last few turns, starting with a user turn and alternating roles."""
    out: list[dict] = []
    for t in turns[-10:]:
        if out and out[-1]['role'] == t.role:
            out[-1]['content'] += '\n\n' + t.content
        else:
            out.append({'role': t.role, 'content': t.content})
    while out and out[0]['role'] != 'user':
        out.pop(0)
    return out


BRANCH_FIT = {
    'Computer Science (CSE)': 'the most direct route into software, product and data roles',
    'Information Science (ISE)': 'nearly the same software placements as CSE at most colleges',
    'AI & ML': 'software roles with an AI/ML focus; the core is still CSE fundamentals',
    'AI & Data Science': 'software and analytics roles with a data focus',
    'Electronics & Communication (ECE)': 'opens electronics, VLSI, embedded and telecom roles, and ECE '
                                         'students also get software offers',
    'Electrical & Electronics (EEE)': 'power, electrical and core industry roles; software is possible with extra effort',
    'Mechanical': 'core manufacturing, automotive and design roles',
    'Civil': 'construction, infrastructure and government-sector roles',
    'Cyber Security': 'software roles with a security specialisation',
}


def _offline_answer(question: str, rows: list[dict]) -> str:
    """Grounded comparison built only from the shown data and fixed branch facts."""
    if not rows:
        return instant_answer(question)
    lines = []
    for exam, key in (('KCET', 'kcet'), ('COMEDK', 'comedk')):
        ranked = sorted((r for r in rows if r[key]), key=lambda r: r[key])
        if len(ranked) >= 2:
            top, rest = ranked[0], ranked[1:]
            others = (', '.join(f"{r['college']} {_short(r['branch'])}" for r in rest)
                      if len(rest) <= 2 else 'the other options listed')
            lines.append(f"**{top['college']} {_short(top['branch'])}** was in higher demand "
                         f"than {others} in 2025 {exam}: it filled with better-ranked students. Higher demand usually "
                         'reflects reputation and placements, but the right pick depends on what you want to do.')
            break
    branches = list(dict.fromkeys(r['branch'] for r in rows))
    bullets = [f"- **{_short(b)}**: {BRANCH_FIT[b]}" for b in branches if b in BRANCH_FIT]
    if len(branches) > 1 and bullets:
        lines.append('**Branch fit**\n' + '\n'.join(bullets))
    lines.append('**How to decide**\n- Pick the branch you actually want first, then the stronger college for it\n'
                 "- Compare each college's official placement report and NIRF rank\n"
                 '- Factor in fees, location and commute')
    lines.append('Use **College Intelligence** to see which of these fit your exact rank and category.')
    return '\n\n'.join(lines)


def compare_seats_answer(c: CompareContext) -> str:
    """Which of these seats suits this rank, from the report's own numbers."""
    def cut(s):
        return s.estimate or s.last_cutoff or 0

    def label(s):
        return f'{s.college} ({s.code})' if s.code else s.college

    ranked = sorted(c.seats, key=cut)
    top, easiest = ranked[0], ranked[-1]
    stretch = ('Reach', 'Long shot')
    fits = [s for s in ranked if s.band not in stretch]
    lines = [f'**For your {c.exam} rank {c.rank:,.0f} ({c.category})**']
    meaning = {'Reach': 'possible only if cutoffs move in your favour', 'Target': 'close match for your rank',
               'Safer': 'comfortably within your rank', 'Long shot': 'it closed well before your rank'}
    for s in ranked:
        seen = f'closed at {s.last_cutoff:,.0f} in {s.last_year}' if s.last_cutoff and s.last_year else 'no published cutoff'
        guess = f', we expect about {s.estimate:,.0f}' if s.estimate else ''
        lines.append(f'- **{label(s)}**, {s.branch}: {seen}{guess}. **{s.band}**: {meaning[s.band]}.')
    out = ['\n'.join(lines)]
    if cut(top) != cut(easiest):
        out.append(f'**My suggestion:** put **{label(top)}** first. It fills with better-ranked students, which usually means stronger demand. '
                   + ("It's a long shot for you, but listing" if top.band == 'Long shot' else 'Listing')
                   + ' it first never costs you a seat lower down. '
                   + (f'Keep **{label(easiest)}** below it as the safer choice.' if easiest.band not in stretch
                      else 'Add at least two **Safer** choices below these, because all of them are a stretch.'))
    elif not fits:
        out.append('All of these are a stretch for your rank, so add at least two **Safer** choices below them.')
    about = []
    for s in ranked:
        bits = [f'NIRF {s.nirf} in India' if s.nirf else '', f'median salary Rs {s.median_salary / 100000:.2f} lakh'.replace('.00', '') if s.median_salary else '',
                f'{s.placed_percent}% placed' if s.placed_percent else '', f'yearly fee Rs {s.annual_fee:,}' if s.annual_fee else '']
        if any(bits):
            about.append(f"- **{label(s)}**: {', '.join(b for b in bits if b)}")
    if about:
        out.append('**The colleges** (whole-college figures)\n' + '\n'.join(about))
    branches = list(dict.fromkeys(s.branch for s in ranked))
    cities = list(dict.fromkeys(s.city for s in ranked if s.city))
    checks = []
    if len(branches) > 1:
        checks.append('**Branch first:** these are different branches. Pick the one you would enjoy for four years before the college name')
    if len(cities) > 1:
        checks.append(f'**City:** {" vs ".join(cities)}. Think about hostel cost and distance from home')
    checks.append("**Placements:** compare each college's own placement report for your branch, plus its NIRF rank and fees")
    out.append('**Before you decide**\n' + '\n'.join(f'- {x}' for x in checks))
    return '\n\n'.join(out)


async def _compare(c: CompareContext, messages: list[dict]):
    answer = compare_seats_answer(c)
    yield answer
    if provider() != 'claude':      # small local models misread ranks; the answer above is complete without them
        return
    system = (_system() + '\n\nThe student has just been shown this comparison. Do not repeat its numbers. Add two or three '
              'sentences on what is different about studying at these colleges, then ask what matters most to them.\n\n' + answer)
    stream = _claude_stream(system, messages)
    try:
        first = await asyncio.wait_for(stream.__anext__(), settings.assistant_first_token_seconds)
        yield '\n\n' + first
        async for text in stream:
            yield text
    except (asyncio.TimeoutError, StopAsyncIteration, anthropic.APIError, httpx.HTTPError, RuntimeError, ValueError):
        return


async def _answer(messages: list[dict], prior: list[str] | None = None):
    question = messages[-1]['content']
    if prior is None:
        prior = [m['content'] for m in messages[:-1] if m['role'] == 'user']
    ctx = analyse(question, prior)
    rows = ctx.rows if ctx.mode == 'compare' else []

    mode = provider()
    college_question = ctx.mode in ('eligibility', 'compare', 'unknown', 'ambiguous')
    # Small local models misread rank direction, so college answers on them stay grounded in the data.
    grounded = mode == 'offline' or (college_question and mode == 'qwen'
                                     and not settings.assistant_qwen_college_answers)

    if ctx.mode == 'ambiguous':
        yield ambiguous_answer(ctx)
        return
    if ctx.mode == 'unknown' and grounded:
        yield unknown_answer(ctx)
        return

    shown = ''
    if ctx.mode == 'eligibility':
        shown = eligibility_block(ctx)
        yield shown + '\n\n'
        if grounded:
            yield eligibility_notes(ctx)
            return
    elif rows:
        # Exact sourced numbers go to the visitor immediately.
        shown = display_block(rows, verdict=not grounded)
        note = compare_rank_note(ctx)
        yield shown + ('\n\n' + note if note else '') + '\n\n'
        if grounded:
            yield _offline_answer(question, rows)
            return

    system = _system()
    if shown:
        system += ('\n\nCollege data (already shown to the visitor, do not repeat the numbers):\n' + shown +
                   (f'\nVisitor: {ctx.exam} rank {ctx.rank:,}, category {ctx.category}.' if ctx.rank else ''))
    elif ctx.mode == 'unknown':
        system += (f'\n\nThe visitor asked about "{ctx.unknown}", which is not in Namma College\'s 2025 KCET/COMEDK '
                   'records. Say so briefly; if you recognise the college, share general guidance without '
                   'inventing cutoff ranks.')
    stream = _claude_stream(system, messages) if mode == 'claude' else _qwen_stream(system, messages)
    deadline = settings.assistant_first_token_seconds

    try:
        first = await asyncio.wait_for(stream.__anext__(), deadline)
    except (asyncio.TimeoutError, StopAsyncIteration, anthropic.APIError, httpx.HTTPError,
            RuntimeError, ValueError):
        await stream.aclose()
        if ctx.mode == 'eligibility':
            yield eligibility_notes(ctx)
        elif ctx.mode == 'unknown':
            yield unknown_answer(ctx)
        else:
            yield _offline_answer(question, rows)
        return
    yield first
    try:
        async for text in stream:
            yield text
    except (anthropic.APIError, httpx.HTTPError, RuntimeError, ValueError):
        yield '\n\n_(The answer was interrupted — please ask again.)_'


async def _logged(stream, question: str, prior: list[str]):
    """Pass the answer through unchanged, then record the exchange in the activity log."""
    from app.core.activity import current_request, log_event
    request_ctx = current_request()
    started = time.perf_counter()
    first_ms, parts, failed = None, [], None
    try:
        async for chunk in stream:
            if first_ms is None:
                first_ms = int((time.perf_counter() - started) * 1000)
            parts.append(chunk)
            yield chunk
    except Exception as exc:
        failed = exc
        raise
    finally:
        answer = ''.join(parts)
        ctx = analyse(question, prior)
        log_event('assistant', 'chat_failed' if failed else 'chat_answered',
                  question[:140], level='error' if failed else 'info',
                  actor_id=request_ctx.get('actor_id'),
                  details={'question': question[:600], 'answer_preview': answer[:600], 'answer_chars': len(answer),
                           'intent': ctx.mode, 'colleges': [c.name for c in ctx.colleges],
                           'rank': ctx.rank, 'provider': provider(), 'first_byte_ms': first_ms,
                           'total_ms': int((time.perf_counter() - started) * 1000),
                           'turns_in_conversation': len(prior) + 1,
                           'error': type(failed).__name__ if failed else None})


@router.post('/chat')
async def chat(body: AssistantRequest, request: Request):
    _check_rate(request)
    messages = _normalise(body.messages)
    if not messages or messages[-1]['role'] != 'user':
        raise HTTPException(422, 'The last message must be from the user.')
    prior = [t.content for t in body.messages[:-1] if t.role == 'user']
    return StreamingResponse(
        _logged(_compare(body.compare, messages) if body.compare else _answer(messages, prior), messages[-1]['content'], prior),
        media_type='text/plain; charset=utf-8',
        headers={'Cache-Control': 'no-store', 'X-Accel-Buffering': 'no', 'X-Assistant-Mode': provider()},
    )


@router.get('/status')
def status():
    mode = provider()
    return {'live_model': mode != 'offline', 'provider': mode,
            'model': settings.assistant_model if mode == 'claude' else _qwen_model() if mode == 'qwen' else None}
