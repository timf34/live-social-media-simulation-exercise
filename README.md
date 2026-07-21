# Signal — live social media simulation

A Twitter/X-lookalike feed ("**Signal**") for tabletop crisis exercises. A facilitator enters
exercise developments on a control page; an LLM (via OpenRouter) generates plausible
social-media reactions from ~40 fictional accounts, which are published gradually into a live
feed over Server-Sent Events. Designed to run full-screen on TVs around the room, on a single
machine, with no external dependencies beyond the (optional) LLM API.

All accounts, people, companies and events are fictional; the feed carries a persistent
"LIVE SIMULATION — FICTIONAL CONTENT" badge.

## Quick start

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env          # optional — add your OpenRouter key here
.venv/bin/python seed.py      # create signal.db + demo scenario (~30 posts)
.venv/bin/python app.py
```

- Feed (for the TVs): http://127.0.0.1:5000/
- Control room (facilitator): http://127.0.0.1:5000/control

Without an `OPENROUTER_API_KEY` (or with `MOCK_LLM=1`) the app uses a deterministic **mock
generator**, so everything works offline — useful for rehearsals and testing.

## Facilitator workflow

1. On `/control`, enter a development: title, description, private context (facilitator-only,
   guides the LLM but is never quoted verbatim), status (public / leaked / rumoured /
   confidential), intensity (1–10) and how many posts to generate.
2. **Generate posts** — drafts appear in the queue. Edit any text inline, delete or
   regenerate individual drafts.
3. Choose a publish window (now / 1 / 5 / 10 min) and hit **Publish**. Posts are spread
   unevenly across the window and appear one-by-one in every open feed.
4. **Pause / Resume** halts and restarts the scheduled queue (takes effect within a second).
5. Manual posts (pick an account, write the text) publish immediately. Trending topics can be
   edited by hand; the LLM also updates them with each generation, and a running scenario
   summary is maintained so later generations stay coherent.

## Presentation mode (on the feed)

- `F` — toggle fullscreen presentation mode: larger text, hidden nav, cursor auto-hides,
  slow auto-scroll that jumps back to the top when new posts arrive.
- `Space` — pause/resume the auto-scroll.
- Feeds reconnect automatically if the connection drops and backfill any missed posts.

## Configuration (`.env`)

| Variable | Meaning |
|---|---|
| `OPENROUTER_API_KEY` | OpenRouter API key. Empty → mock generator. |
| `OPENROUTER_MODEL` | Model id, default `openai/gpt-5.4-mini`. |
| `MOCK_LLM` | Set to `1` to force the mock generator. |

## Architecture

Flask + SQLAlchemy + SQLite, Jinja templates, vanilla JS. One background thread polls the
database every second and publishes due posts to all connected feeds via SSE (an in-process
broker with one queue per client). No Redis, no Celery, no auth — single-machine local use.

```
control page ── /api/generate ──> generator (OpenRouter or mock, validated JSON)
     │                                   │
     │  edit / publish APIs              ▼
     └────────────────────────> SQLite (drafts → scheduled → published)
                                         │
                     publisher thread (1s poll, honours pause)
                                         │
                                   SSE broker ──> /events ──> feed pages
```

## Tests

```bash
.venv/bin/python -m pytest
```
