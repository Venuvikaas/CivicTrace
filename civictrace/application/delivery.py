"""Delivery acknowledgements are operational metadata, never workflow authority."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol, cast

from sqlalchemy import text
from sqlalchemy.orm import Session

from civictrace.domain.identity import utcnow
from civictrace.domain.integrity import IntegrityError


@dataclass(frozen=True)
class DeliveryReceipt:
    event_id: str
    message_id: str


class Publisher(Protocol):
    def __call__(
        self, event_id: str, aggregate: str, payload: dict[str, object]
    ) -> DeliveryReceipt: ...


def acknowledged(value: object, event_id: str) -> bool:
    return (
        isinstance(value, DeliveryReceipt)
        and value.event_id == event_id
        and isinstance(value.message_id, str)
        and re.fullmatch(r"[A-Za-z0-9:_-]{1,128}", value.message_id) is not None
    )


def database_now(session: Session) -> datetime:
    if session.get_bind().dialect.name == "postgresql":
        return cast(datetime, session.execute(text("SELECT clock_timestamp()")).scalar_one())
    return utcnow()


def delivery_unavailable() -> IntegrityError:
    return IntegrityError(
        "broker_unavailable", "Delivery is unavailable; durable work is retained.", 503
    )
