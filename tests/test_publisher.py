from datetime import timedelta

from app import _schedule_gradually
from models import Post, get_state, utcnow
from publisher import Broker, publish_due_posts


def make_draft(session, username="ml_leaks", text="queued post", delay=0, **kw):
    post = Post(account_username=username, text=text, status="draft", delay_seconds=delay, **kw)
    session.add(post)
    session.commit()
    return post


def test_publish_due_posts_publishes_only_due(session):
    due = make_draft(session, text="due now")
    future = make_draft(session, text="later")
    due.status = "scheduled"
    due.scheduled_at = utcnow() - timedelta(seconds=1)
    future.status = "scheduled"
    future.scheduled_at = utcnow() + timedelta(minutes=5)
    session.commit()

    published = publish_due_posts(session)
    ids = {p.id for p in published}
    assert due.id in ids
    assert future.id not in ids
    assert session.get(Post, due.id).status == "published"
    assert session.get(Post, future.id).status == "scheduled"


def test_publish_due_posts_respects_pause(session):
    post = make_draft(session, text="paused post")
    post.status = "scheduled"
    post.scheduled_at = utcnow() - timedelta(seconds=1)
    state = get_state(session)
    state.is_paused = True
    session.commit()

    assert publish_due_posts(session) == []
    assert session.get(Post, post.id).status == "scheduled"

    state.is_paused = False
    session.commit()
    assert [p.id for p in publish_due_posts(session)] == [post.id]


def test_schedule_gradually_spreads_and_orders(session):
    drafts = [make_draft(session, text=f"post {i}", delay=i * 10) for i in range(5)]
    # make post 3 a reply to post 1
    drafts[3].reply_to_post_id = drafts[1].id
    session.commit()

    _schedule_gradually(session, drafts, window_seconds=60)
    now = utcnow()
    times = [d.scheduled_at for d in drafts]
    assert all(d.status == "scheduled" for d in drafts)
    assert all(now - timedelta(seconds=2) <= t <= now + timedelta(seconds=70) for t in times)
    # order preserved (drafts passed in delay order)
    assert times == sorted(times)
    # reply lands after its parent
    assert drafts[3].scheduled_at > drafts[1].scheduled_at


def test_broker_broadcast_and_drop():
    broker = Broker()
    q = broker.subscribe()
    assert broker.client_count() == 1
    broker.broadcast("post", {"id": 1})
    msg = q.get_nowait()
    assert msg.startswith("event: post\n")
    assert '"id": 1' in msg

    # fill the queue: client should be dropped rather than blocking
    for _ in range(300):
        broker.broadcast("post", {"x": 1})
    assert broker.client_count() == 0
