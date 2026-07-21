import json
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    create_engine,
    event,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, scoped_session, sessionmaker

import config

engine = create_engine(
    config.DATABASE_URL,
    connect_args={"check_same_thread": False} if config.DATABASE_URL.startswith("sqlite") else {},
)


@event.listens_for(engine, "connect")
def _set_sqlite_pragmas(dbapi_connection, _record):
    if config.DATABASE_URL.startswith("sqlite"):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.close()


SessionLocal = scoped_session(sessionmaker(bind=engine, expire_on_commit=False))


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class Account(Base):
    __tablename__ = "accounts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(128))
    bio: Mapped[str] = mapped_column(Text, default="")
    archetype: Mapped[str] = mapped_column(String(64), default="ordinary")
    style: Mapped[str] = mapped_column(Text, default="")
    worldview: Mapped[str] = mapped_column(Text, default="")
    reliability: Mapped[str] = mapped_column(String(32), default="medium")
    follower_count: Mapped[int] = mapped_column(Integer, default=100)
    verified: Mapped[bool] = mapped_column(Boolean, default=False)
    avatar_color: Mapped[str] = mapped_column(String(16), default="#1d9bf0")

    def to_dict(self):
        return {
            "username": self.username,
            "display_name": self.display_name,
            "bio": self.bio,
            "archetype": self.archetype,
            "follower_count": self.follower_count,
            "verified": self.verified,
            "avatar_color": self.avatar_color,
        }


class Event(Base):
    __tablename__ = "events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(256))
    description: Mapped[str] = mapped_column(Text, default="")
    private_context: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(32), default="public")  # public/leaked/rumoured/confidential
    intensity: Mapped[int] = mapped_column(Integer, default=5)  # 1-10
    summary_after_event: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Post(Base):
    __tablename__ = "posts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_username: Mapped[str] = mapped_column(String(64), index=True)
    text: Mapped[str] = mapped_column(Text)
    post_type: Mapped[str] = mapped_column(String(16), default="original")  # original/reply/quote/repost
    reply_to_post_id: Mapped[int | None] = mapped_column(ForeignKey("posts.id"), nullable=True)
    quote_post_id: Mapped[int | None] = mapped_column(ForeignKey("posts.id"), nullable=True)
    reply_count: Mapped[int] = mapped_column(Integer, default=0)
    repost_count: Mapped[int] = mapped_column(Integer, default=0)
    like_count: Mapped[int] = mapped_column(Integer, default=0)
    view_count: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(16), default="draft", index=True)  # draft/scheduled/published/cancelled
    delay_seconds: Mapped[int] = mapped_column(Integer, default=0)  # LLM-suggested ordering within a batch
    event_id: Mapped[int | None] = mapped_column(ForeignKey("events.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    def to_dict(self, session=None, include_refs=True):
        d = {
            "id": self.id,
            "account_username": self.account_username,
            "text": self.text,
            "post_type": self.post_type,
            "reply_to_post_id": self.reply_to_post_id,
            "quote_post_id": self.quote_post_id,
            "reply_count": self.reply_count,
            "repost_count": self.repost_count,
            "like_count": self.like_count,
            "view_count": self.view_count,
            "status": self.status,
            "scheduled_at": self.scheduled_at.isoformat() + "Z" if self.scheduled_at else None,
            "published_at": self.published_at.isoformat() + "Z" if self.published_at else None,
        }
        if session is not None:
            account = session.query(Account).filter_by(username=self.account_username).first()
            d["account"] = account.to_dict() if account else None
            if include_refs and self.quote_post_id:
                quoted = session.get(Post, self.quote_post_id)
                d["quoted_post"] = quoted.to_dict(session, include_refs=False) if quoted else None
            if include_refs and self.reply_to_post_id:
                parent = session.get(Post, self.reply_to_post_id)
                d["reply_to"] = (
                    {"id": parent.id, "account_username": parent.account_username} if parent else None
                )
        return d


class SimulationState(Base):
    __tablename__ = "simulation_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    scenario_summary: Mapped[str] = mapped_column(Text, default="")
    trending_topics_json: Mapped[str] = mapped_column(Text, default="[]")
    is_paused: Mapped[bool] = mapped_column(Boolean, default=False)

    @property
    def trending_topics(self):
        try:
            return json.loads(self.trending_topics_json)
        except (ValueError, TypeError):
            return []

    @trending_topics.setter
    def trending_topics(self, topics):
        self.trending_topics_json = json.dumps(topics)


def get_state(session) -> SimulationState:
    state = session.get(SimulationState, 1)
    if state is None:
        state = SimulationState(id=1)
        session.add(state)
        session.commit()
    return state


def init_db():
    Base.metadata.create_all(engine)
