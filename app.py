import random
import threading
from datetime import timedelta

from flask import Flask, Response, jsonify, render_template, request

import config
from generator import GenerationError, get_generator
from models import Account, Event, Post, SessionLocal, get_state, init_db, utcnow
from publisher import broker, sse_stream, start_publisher

app = Flask(__name__)


@app.teardown_appcontext
def remove_session(exc=None):
    SessionLocal.remove()


# ---------- pages ----------

@app.route("/")
def feed():
    return render_template("feed.html")


@app.route("/control")
def control():
    session = SessionLocal()
    accounts = session.query(Account).order_by(Account.follower_count.desc()).all()
    return render_template("control.html", accounts=accounts, mock=config.use_mock_llm(),
                           model=config.OPENROUTER_MODEL)


# ---------- SSE ----------

@app.route("/events")
def events():
    q = broker.subscribe()

    def stream():
        try:
            yield from sse_stream(q)
        finally:
            broker.unsubscribe(q)

    return Response(stream(), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ---------- feed API ----------

@app.route("/api/posts")
def api_posts():
    session = SessionLocal()
    since = request.args.get("since", type=int)
    limit = min(request.args.get("limit", 100, type=int), 300)
    query = session.query(Post).filter(Post.status == "published")
    if since:
        query = query.filter(Post.id > since)
    posts = query.order_by(Post.published_at.desc(), Post.id.desc()).limit(limit).all()
    return jsonify({"posts": [p.to_dict(session) for p in posts]})


@app.route("/api/state")
def api_state():
    session = SessionLocal()
    state = get_state(session)
    scheduled = session.query(Post).filter(Post.status == "scheduled").count()
    drafts = session.query(Post).filter(Post.status == "draft").count()
    next_at = (
        session.query(Post.scheduled_at).filter(Post.status == "scheduled")
        .order_by(Post.scheduled_at).limit(1).scalar()
    )
    return jsonify({
        "is_paused": state.is_paused,
        "trending_topics": state.trending_topics,
        "scenario_summary": state.scenario_summary,
        "scheduled_count": scheduled,
        "draft_count": drafts,
        "next_scheduled_at": next_at.isoformat() + "Z" if next_at else None,
        "mock_llm": config.use_mock_llm(),
        "sse_clients": broker.client_count(),
    })


# ---------- generation & drafts ----------

@app.route("/api/generate", methods=["POST"])
def api_generate():
    data = request.get_json(force=True, silent=True) or {}
    title = (data.get("title") or "").strip()
    if not title:
        return jsonify({"error": "Event title is required."}), 400
    session = SessionLocal()

    event = Event(
        title=title,
        description=(data.get("description") or "").strip(),
        private_context=(data.get("private_context") or "").strip(),
        status=data.get("status") if data.get("status") in ("public", "leaked", "rumoured", "confidential") else "public",
        intensity=max(1, min(10, int(data.get("intensity") or 5))),
    )
    session.add(event)
    session.commit()

    accounts = session.query(Account).all()
    recent = (
        session.query(Post).filter(Post.status == "published")
        .order_by(Post.published_at.desc()).limit(40).all()
    )[::-1]
    state = get_state(session)
    n = max(1, min(50, int(data.get("count") or 12)))

    try:
        result = get_generator().generate_posts(event, state.scenario_summary, recent, accounts, n, event.intensity)
    except GenerationError as exc:
        session.delete(event)
        session.commit()
        return jsonify({"error": str(exc)}), 502

    batch_ids = []
    for item in result["posts"]:
        post = Post(
            account_username=item["username"],
            text=item["text"],
            post_type=item["post_type"],
            reply_to_post_id=(batch_ids[item["reply_to_index"]] if item["reply_to_index"] is not None
                              else item["reply_to_post_id"]),
            quote_post_id=(batch_ids[item["quote_index"]] if item["quote_index"] is not None
                           else item["quote_post_id"]),
            reply_count=random.randint(0, 40),
            repost_count=random.randint(0, 200),
            like_count=random.randint(2, 2000),
            view_count=random.randint(500, 120000),
            status="draft",
            delay_seconds=item["delay_seconds"],
            event_id=event.id,
        )
        session.add(post)
        session.flush()
        batch_ids.append(post.id)
    if result["trending_topics"]:
        state.trending_topics = result["trending_topics"]
    session.commit()
    broker.broadcast("state", {"trending_topics": state.trending_topics})
    return jsonify({"event_id": event.id, "drafts": [
        session.get(Post, pid).to_dict(session) for pid in batch_ids
    ]})


@app.route("/api/drafts")
def api_drafts():
    session = SessionLocal()
    drafts = (
        session.query(Post).filter(Post.status.in_(["draft", "scheduled"]))
        .order_by(Post.delay_seconds, Post.id).all()
    )
    return jsonify({"drafts": [p.to_dict(session) for p in drafts]})


@app.route("/api/drafts/<int:post_id>", methods=["PATCH", "DELETE"])
def api_draft(post_id):
    session = SessionLocal()
    post = session.get(Post, post_id)
    if post is None or post.status not in ("draft", "scheduled"):
        return jsonify({"error": "Draft not found."}), 404
    if request.method == "DELETE":
        post.status = "cancelled"
        session.commit()
        return jsonify({"ok": True})
    data = request.get_json(force=True, silent=True) or {}
    text = (data.get("text") or "").strip()
    if not text:
        return jsonify({"error": "Text cannot be empty."}), 400
    post.text = text
    session.commit()
    return jsonify({"draft": post.to_dict(session)})


@app.route("/api/drafts/<int:post_id>/regenerate", methods=["POST"])
def api_regenerate(post_id):
    session = SessionLocal()
    post = session.get(Post, post_id)
    if post is None or post.status not in ("draft", "scheduled"):
        return jsonify({"error": "Draft not found."}), 404
    event = session.get(Event, post.event_id) if post.event_id else None
    if event is None:
        return jsonify({"error": "Draft has no linked event; edit it manually instead."}), 400
    accounts = session.query(Account).all()
    account = next((a for a in accounts if a.username == post.account_username), None)
    state = get_state(session)
    recent = (
        session.query(Post).filter(Post.status == "published")
        .order_by(Post.published_at.desc()).limit(40).all()
    )[::-1]
    try:
        result = get_generator().generate_posts(event, state.scenario_summary, recent,
                                                [account] if account else accounts, 1, event.intensity)
    except GenerationError as exc:
        return jsonify({"error": str(exc)}), 502
    new = result["posts"][0]
    post.text = new["text"]
    post.post_type = new["post_type"] if new["post_type"] == "original" or post.reply_to_post_id or post.quote_post_id else "original"
    session.commit()
    return jsonify({"draft": post.to_dict(session)})


@app.route("/api/drafts/clear", methods=["POST"])
def api_clear_drafts():
    session = SessionLocal()
    n = (
        session.query(Post).filter(Post.status.in_(["draft", "scheduled"]))
        .update({"status": "cancelled"}, synchronize_session=False)
    )
    session.commit()
    return jsonify({"cleared": n})


# ---------- publishing ----------

def _schedule_gradually(session, drafts, window_seconds, rng=None):
    """Assign jittered scheduled_at times across the window, preserving delay order
    and ensuring replies/quotes land after their in-batch parents."""
    rng = rng or random
    now = utcnow()
    n = len(drafts)
    slot = window_seconds / n if n else 0
    offsets = sorted(
        min(window_seconds, max(0, slot * i + rng.uniform(-slot / 2, slot / 2)))
        for i in range(n)
    )
    times = {}
    for post, offset in zip(drafts, offsets):  # drafts already ordered by delay_seconds, id
        t = now + timedelta(seconds=offset)
        parent_id = post.reply_to_post_id or post.quote_post_id
        if parent_id in times:
            t = max(t, times[parent_id] + timedelta(seconds=2))
        times[post.id] = t
        post.scheduled_at = t
        post.status = "scheduled"
    session.commit()


def _update_summary_async(event_id, post_ids):
    def run():
        session = SessionLocal()
        try:
            event = session.get(Event, event_id) if event_id else None
            posts = [session.get(Post, pid) for pid in post_ids]
            posts = [p for p in posts if p]
            state = get_state(session)
            summary = get_generator().update_summary(state.scenario_summary, event, posts)
            state.scenario_summary = summary
            if event:
                event.summary_after_event = summary
            session.commit()
        except Exception as exc:
            print(f"[summary] update failed: {exc}")
        finally:
            SessionLocal.remove()

    threading.Thread(target=run, daemon=True).start()


@app.route("/api/publish", methods=["POST"])
def api_publish():
    data = request.get_json(force=True, silent=True) or {}
    session = SessionLocal()
    drafts = (
        session.query(Post).filter(Post.status == "draft")
        .order_by(Post.delay_seconds, Post.id).all()
    )
    if not drafts:
        return jsonify({"error": "No drafts to publish."}), 400
    window = int(data.get("window_seconds") or 0)
    if window <= 0:  # publish now
        now = utcnow()
        for post in drafts:
            post.status = "published"
            post.published_at = now
        session.commit()
        for post in drafts:
            broker.broadcast("post", post.to_dict(session))
    else:
        _schedule_gradually(session, drafts, window)
    _update_summary_async(drafts[0].event_id, [p.id for p in drafts])
    return jsonify({"published": window <= 0, "scheduled": window > 0, "count": len(drafts)})


@app.route("/api/pause", methods=["POST"])
def api_pause():
    session = SessionLocal()
    state = get_state(session)
    state.is_paused = True
    session.commit()
    broker.broadcast("state", {"is_paused": True})
    return jsonify({"is_paused": True})


@app.route("/api/resume", methods=["POST"])
def api_resume():
    session = SessionLocal()
    state = get_state(session)
    state.is_paused = False
    session.commit()
    broker.broadcast("state", {"is_paused": False})
    return jsonify({"is_paused": False})


@app.route("/api/manual_post", methods=["POST"])
def api_manual_post():
    data = request.get_json(force=True, silent=True) or {}
    session = SessionLocal()
    username = (data.get("username") or "").strip().lstrip("@")
    text = (data.get("text") or "").strip()
    account = session.query(Account).filter_by(username=username).first()
    if account is None:
        return jsonify({"error": f"Unknown account @{username}."}), 400
    if not text:
        return jsonify({"error": "Text cannot be empty."}), 400
    post = Post(
        account_username=username, text=text, post_type="original",
        reply_count=0, repost_count=0, like_count=random.randint(0, 50),
        view_count=random.randint(100, 5000),
        status="published", published_at=utcnow(),
    )
    session.add(post)
    session.commit()
    broker.broadcast("post", post.to_dict(session))
    return jsonify({"post": post.to_dict(session)})


@app.route("/api/trending", methods=["POST"])
def api_trending():
    data = request.get_json(force=True, silent=True) or {}
    topics = data.get("topics")
    if not isinstance(topics, list):
        return jsonify({"error": "topics must be a list."}), 400
    cleaned = []
    for t in topics[:8]:
        if isinstance(t, dict) and (t.get("topic") or "").strip():
            cleaned.append({"topic": t["topic"].strip()[:60], "posts": str(t.get("posts", ""))[:20]})
    session = SessionLocal()
    state = get_state(session)
    state.trending_topics = cleaned
    session.commit()
    broker.broadcast("state", {"trending_topics": cleaned})
    return jsonify({"trending_topics": cleaned})


@app.route("/api/published")
def api_published():
    session = SessionLocal()
    posts = (
        session.query(Post).filter(Post.status == "published")
        .order_by(Post.published_at.desc()).limit(20).all()
    )
    return jsonify({"posts": [p.to_dict(session) for p in posts]})


init_db()

if __name__ == "__main__":
    start_publisher()
    print(f"Signal running — feed: http://127.0.0.1:5000/  control: http://127.0.0.1:5000/control")
    print(f"LLM: {'MOCK (no API key)' if config.use_mock_llm() else config.OPENROUTER_MODEL}")
    app.run(host="127.0.0.1", port=5000, threaded=True, use_reloader=False)
