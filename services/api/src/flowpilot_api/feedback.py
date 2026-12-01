"""Pilot feedback: short messages a signed-in person sends to the pilot operator.

Feedback belongs to the account, not a workspace. Only its author and the
operator (through the command line) can read it. The author can delete it, and
nothing else expires it. The message text is never logged.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import OperationalError

from flowpilot_api.work_service import Principal

SENDS_PER_DAY = 10
STORED_PER_USER = 50
SCREENS = ("start", "today", "work", "inbox", "notes", "access", "data")
_FIELDS = "id, category, screen, message, created_at"
_ALLOWED_CONTROLS = frozenset("\t\n\r")


class FeedbackRateLimited(Exception):
    def __init__(self, retry_after: int):
        super().__init__("Feedback send limit reached")
        self.retry_after = retry_after


class FeedbackStoreFull(Exception):
    pass


class FeedbackNotFound(Exception):
    pass


class FeedbackUnavailable(Exception):
    pass


def _forbidden(char: str) -> bool:
    code = ord(char)
    return (
        (code < 0x20 and char not in _ALLOWED_CONTROLS)
        or 0x7F <= code <= 0x9F
        or 0xD800 <= code <= 0xDFFF
    )


class FeedbackCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    category: Literal["bug", "idea", "other"] = "other"
    message: str = Field(min_length=1, max_length=2000)
    screen: Literal["start", "today", "work", "inbox", "notes", "access", "data"] | None = None

    @field_validator("message")
    @classmethod
    def has_text(cls, message: str) -> str:
        if not message.strip():
            raise ValueError("Enter feedback text")
        if any(_forbidden(char) for char in message):
            raise ValueError("Remove control characters or invalid Unicode")
        return message


@dataclass(frozen=True)
class Feedback:
    id: UUID
    category: str
    screen: str | None
    message: str
    created_at: datetime


@dataclass(frozen=True)
class FeedbackList:
    items: list[Feedback]


def _lock_timeout(exc: OperationalError) -> bool:
    return getattr(exc.orig, "sqlstate", None) == "55P03"


class FeedbackService:
    def __init__(self, engine: Engine):
        self.engine = engine

    def create(self, principal: Principal, payload: FeedbackCreate) -> Feedback:
        try:
            with self.engine.begin() as connection:
                return self._create(connection, principal, payload)
        except OperationalError as exc:
            if _lock_timeout(exc):
                raise FeedbackUnavailable from exc
            raise

    def _create(
        self, connection: Connection, principal: Principal, payload: FeedbackCreate
    ) -> Feedback:
        # A stuck lock holder must not hang the request; time out as unavailable.
        connection.execute(text("SET LOCAL lock_timeout = '5s'"))
        identity = {"issuer": principal.issuer, "subject": principal.subject}
        connection.execute(
            text("""INSERT INTO users (id, issuer, subject)
            VALUES (:id, :issuer, :subject) ON CONFLICT (issuer, subject) DO NOTHING"""),
            identity | {"id": uuid4()},
        )
        # The user row lock serializes this person's sends, so both limits hold
        # under concurrent requests.
        user_id = connection.execute(
            text(
                "SELECT id FROM users WHERE issuer=:issuer AND subject=:subject FOR NO KEY UPDATE"
            ),
            identity,
        ).scalar_one()
        recent, wait = connection.execute(
            text("""SELECT count(*), CEIL(EXTRACT(EPOCH FROM (
                min(created_at) + interval '24 hours' - statement_timestamp())))
            FROM (SELECT created_at FROM pilot_feedback
                  WHERE user_id=:user AND created_at > statement_timestamp() - interval '24 hours'
                  ORDER BY created_at DESC LIMIT :limit) window_sends"""),
            {"user": user_id, "limit": SENDS_PER_DAY},
        ).one()
        if recent >= SENDS_PER_DAY:
            # Seconds until the oldest counted send leaves the window.
            raise FeedbackRateLimited(max(1, min(86400, int(wait or 1))))
        stored = connection.execute(
            text("SELECT count(*) FROM pilot_feedback WHERE user_id=:user"), {"user": user_id}
        ).scalar_one()
        if stored >= STORED_PER_USER:
            raise FeedbackStoreFull
        row = (
            connection.execute(
                text(f"""INSERT INTO pilot_feedback (id, user_id, category, screen, message)
                VALUES (:id, :user, :category, :screen, :message) RETURNING {_FIELDS}"""),
                {
                    "id": uuid4(),
                    "user": user_id,
                    "category": payload.category,
                    "screen": payload.screen,
                    "message": payload.message,
                },
            )
            .mappings()
            .one()
        )
        return Feedback(**row)

    def list(self, principal: Principal) -> FeedbackList:
        with self.engine.begin() as connection:
            rows = (
                connection.execute(
                    text("""SELECT f.id, f.category, f.screen, f.message, f.created_at
                    FROM pilot_feedback f JOIN users u ON u.id=f.user_id
                    WHERE u.issuer=:issuer AND u.subject=:subject
                    ORDER BY f.created_at DESC, f.id DESC LIMIT :limit"""),
                    {
                        "issuer": principal.issuer,
                        "subject": principal.subject,
                        "limit": STORED_PER_USER,
                    },
                )
                .mappings()
                .all()
            )
        return FeedbackList([Feedback(**row) for row in rows])

    def delete(self, principal: Principal, feedback_id: UUID) -> None:
        with self.engine.begin() as connection:
            deleted = connection.execute(
                text("""DELETE FROM pilot_feedback f USING users u
                WHERE f.id=:id AND f.user_id=u.id AND u.issuer=:issuer AND u.subject=:subject
                RETURNING f.id"""),
                {"id": feedback_id, "issuer": principal.issuer, "subject": principal.subject},
            ).first()
        if deleted is None:
            raise FeedbackNotFound


def list_all(engine: Engine, *, limit: int, since: datetime | None = None) -> list[dict]:
    """Operator read of every account's feedback, newest first, in a read-only transaction."""
    where = "WHERE f.created_at >= :since" if since is not None else ""
    with engine.connect() as connection, connection.begin():
        connection.execute(text("SET TRANSACTION READ ONLY"))
        rows = (
            connection.execute(
                text(f"""SELECT f.created_at, f.id, f.user_id, u.subject, f.category, f.screen,
                    f.message
                FROM pilot_feedback f JOIN users u ON u.id=f.user_id {where}
                ORDER BY f.created_at DESC, f.id DESC LIMIT :limit"""),
                {"limit": limit} | ({"since": since} if since is not None else {}),
            )
            .mappings()
            .all()
        )
    return [dict(row) for row in rows]


def delete_for_subject(engine: Engine, issuer: str, subject: str) -> int:
    """Operator deletion of every feedback message for one identity."""
    with engine.begin() as connection:
        return len(
            connection.execute(
                text("""DELETE FROM pilot_feedback f USING users u
                WHERE f.user_id=u.id AND u.issuer=:issuer AND u.subject=:subject
                RETURNING f.id"""),
                {"issuer": issuer, "subject": subject},
            ).all()
        )
