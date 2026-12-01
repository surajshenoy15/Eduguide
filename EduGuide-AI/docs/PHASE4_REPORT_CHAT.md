# Phase 4 — Report-aware Qwen assistant

## Scope

- Adds `chat_sessions` and `chat_messages`, linked to the user and paid prediction. Alembic `0004_chat_sessions` is additive; old reports, cutoffs and payments stay unchanged.
- `POST /api/v1/chat/sessions` creates/reopens one private session per paid prediction, `GET /api/v1/chat/{id}/history` retrieves recent history and trusted report context, `POST /api/v1/chat/{id}/messages/stream` streams SSE (events: `meta`, `delta`, `done`, `error`).
- Each student is restricted to **20 completed or in-progress questions per report per rolling 24 hours**, no more than **3 attempts per minute**. A second active question is rejected. Aborted or failed model calls do not consume the daily limit (minute throttle remains).
- Only the owner's purchased report is sent to Ollama, never another student's details, email, password, payment data, administrative records, or raw database access. Answers are advisory, no probabilities or numerical rank claims from the model. Historical ranks come from verified report metadata emitted separately in `meta`.
- Sentence/paragraph chunks are checked before emission, to suppress model-generated numbers and several certainty claims. **This is a conservative guard, not a formal hallucination-proof guarantee.** Production requires human red-team tests on real approved source data.
- Qwen inference is **not** on the predictions or payment API path. Ollama is private, with no published host port; Nginx chat route disables proxy buffering.
- **Currently disabled by default.** To enable for local use, set `OLLAMA_URL=http://ollama:11434` in your existing `.env`, start `docker compose up -d ollama`, pull and verify `QWEN_MODEL=qwen3.5:4b`, and recreate the API service. **Do not overwrite `.env`.** Memory, VRAM and model startup speed depend on your actual hardware.

## Runtime verification

```
docker compose exec -T api alembic current
docker compose exec -T ollama ollama list
docker compose logs --tail=80 api
# In a local development Python environment with pytest installed:
cd backend
python -m pytest -q
```

The final pytest command above may require installing test dependencies in an isolated developer container; the production image intentionally does not include pytest.

## Testing notes

- Tests cover report payment and ownership, idempotent session creation, conversation history, SSE response persistence, short/long question validation, quota enforcement, blocked parallel calls, and offline Ollama fallback.
- Validate the actual `qwen3.5:4b` checkpoint and license, CPU/GPU runtime, response latency, prompt-injection scenarios, source fidelity and server streaming with the configured model before launch.
- The service stores student questions and answers. Retention/erasure, privacy policy text, child safety and production access controls need policy review before production.
- Session cookies and POST `Origin` validation follow the existing authentication design; apply network-level rate limits in production as well.

## Rollback

Do not use `docker compose down -v`. Leave the migration in place; take a verified backup before deploying. If the model causes operational issues, blank `OLLAMA_URL` and recreate only the API service to disable chat without affecting purchased reports.
