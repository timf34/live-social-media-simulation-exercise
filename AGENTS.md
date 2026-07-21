# Notes for coding agents

## What this is

"Signal": a Flask app that fakes a Twitter/X feed for live tabletop crisis exercises.
Facilitator enters events at `/control`; an LLM (OpenRouter) or the deterministic
`MockGenerator` writes reaction posts; a background thread publishes them gradually; feeds
at `/` receive them over SSE. Single machine, no auth, SQLite.

## Layout

- `app.py` — all routes (pages + JSON API + `/events` SSE), publish/scheduling logic,
  starts the publisher thread when run directly.
- `models.py` — SQLAlchemy models (`Account`, `Event`, `Post`, `SimulationState`), engine,
  `SessionLocal` scoped session, WAL pragmas. `Post.status` lifecycle:
  `draft → scheduled → published` (or `cancelled`).
- `generator.py` — prompt building, `validate_batch()` (the only path by which LLM output
  reaches the DB), `SocialMediaGenerator` (OpenRouter via the `openai` SDK) and
  `MockGenerator`. Both return the same dict shape.
- `publisher.py` — SSE `Broker` (per-client `queue.Queue`) and the 1s-poll publisher loop.
- `seed.py` — drops/recreates tables, loads `data/accounts.json`, seeds the demo scenario.
- `static/js/feed.js` — client-side rendering of all posts (initial load, SSE inserts and
  reconnect backfill share one code path), presentation mode.
- `static/js/control.js` — control-room fetch calls + polling.

## Conventions & gotchas

- Timestamps are naive UTC (`models.utcnow()`); serialized with a trailing `Z`.
- Threading: request handlers and the publisher thread each use `SessionLocal` and call
  `SessionLocal.remove()` when done. Keep SQLite in WAL mode. Never run the app with the
  Werkzeug reloader (it would double-start the publisher thread).
- The feed is rendered entirely client-side from `/api/posts` — there is no Jinja post
  template. If you change `Post.to_dict()`, update `feed.js` rendering to match.
- All LLM output must go through `generator.validate_batch()`; on `GenerationError` the API
  returns the message to the control page and writes nothing.
- Mock mode (`MOCK_LLM=1` or no key) must always keep working — tests rely on it.

## Testing / running

```bash
.venv/bin/python -m pytest          # 22 tests, no network needed
.venv/bin/python seed.py            # reset DB + demo scenario
.venv/bin/python app.py             # http://127.0.0.1:5000/ and /control
```

Tests set `DATABASE_URL` to a temp file and `MOCK_LLM=1` in `tests/conftest.py` before
importing the app — keep that import order if you add fixtures.
