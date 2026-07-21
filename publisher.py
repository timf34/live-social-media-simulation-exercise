"""SSE broker (per-client queues) and the background publishing thread."""
import json
import queue
import threading
import time

from models import Post, SessionLocal, get_state, utcnow


class Broker:
    """Fan-out of server-sent events to connected clients."""

    def __init__(self):
        self._clients: list[queue.Queue] = []
        self._lock = threading.Lock()

    def subscribe(self) -> queue.Queue:
        q = queue.Queue(maxsize=200)
        with self._lock:
            self._clients.append(q)
        return q

    def unsubscribe(self, q: queue.Queue):
        with self._lock:
            if q in self._clients:
                self._clients.remove(q)

    def broadcast(self, event_type: str, data: dict):
        payload = f"event: {event_type}\ndata: {json.dumps(data)}\n\n"
        with self._lock:
            clients = list(self._clients)
        for q in clients:
            try:
                q.put_nowait(payload)
            except queue.Full:
                # Slow/dead client: drop it. Its stream generator will be
                # garbage-collected when the connection closes.
                self.unsubscribe(q)

    def client_count(self) -> int:
        with self._lock:
            return len(self._clients)


broker = Broker()

HEARTBEAT_SECONDS = 15


def sse_stream(q: queue.Queue):
    """Generator for one client's SSE response."""
    yield ": connected\n\n"
    while True:
        try:
            yield q.get(timeout=HEARTBEAT_SECONDS)
        except queue.Empty:
            yield ": heartbeat\n\n"


def publish_due_posts(session) -> list[Post]:
    """Publish scheduled posts whose time has come. Returns published posts."""
    state = get_state(session)
    if state.is_paused:
        return []
    now = utcnow()
    due = (
        session.query(Post)
        .filter(Post.status == "scheduled", Post.scheduled_at <= now)
        .order_by(Post.scheduled_at)
        .all()
    )
    for post in due:
        post.status = "published"
        post.published_at = now
    if due:
        session.commit()
    return due


def publisher_loop(stop_event: threading.Event, poll_seconds: float = 1.0):
    while not stop_event.is_set():
        try:
            session = SessionLocal()
            published = publish_due_posts(session)
            for post in published:
                broker.broadcast("post", post.to_dict(session))
        except Exception as exc:  # keep the loop alive through transient DB errors
            print(f"[publisher] error: {exc}")
        finally:
            SessionLocal.remove()
        stop_event.wait(poll_seconds)


_thread = None
_stop_event = threading.Event()


def start_publisher():
    global _thread
    if _thread is not None and _thread.is_alive():
        return
    _stop_event.clear()
    _thread = threading.Thread(target=publisher_loop, args=(_stop_event,), daemon=True)
    _thread.start()


def stop_publisher():
    _stop_event.set()
