"""Configured Redis delivery adapter. A receipt follows broker acknowledgement."""

from __future__ import annotations

import json
import os
from functools import lru_cache
from typing import Any
from urllib.parse import urlsplit

from dramatiq import Message
from dramatiq.brokers.redis import RedisBroker
from redis import Redis
from redis.backoff import NoBackoff
from redis.retry import Retry

from civictrace.application.delivery import DeliveryReceipt, delivery_unavailable
from civictrace.infrastructure.processing_contract import valid_uuid


class BrokerPublisher:
    def __init__(self, broker: Any, client: Any) -> None:
        self.broker = broker
        self.client = client

    def __call__(
        self, event_id: str, aggregate: str, payload: dict[str, object]
    ) -> DeliveryReceipt:
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        if len(encoded.encode()) > 16384:
            raise delivery_unavailable()
        job_id = payload.get("processing_job_id")
        if "processing_job_id" in payload:
            if not isinstance(job_id, str) or not valid_uuid(job_id):
                raise delivery_unavailable()
            # Identity, source IDs and bytes never come from the queue. Worker
            # execution re-derives current authority from this persisted job ID.
            message: Message[object] = Message(
                queue_name="default",
                actor_name="process_job",
                args=(job_id,),
                kwargs={},
                options={"max_age": 300_000},
            )
            self.broker.declare_queue(message.queue_name)
            accepted = self.broker.enqueue(message)
            message_id = accepted.message_id
        else:
            # Non-processing audit notifications are delivered to a bounded
            # stream. PostgreSQL audit history remains the authoritative record.
            message_id = self.client.xadd(
                "civictrace:events",
                {
                    "event_id": event_id,
                    "aggregate": aggregate,
                    "payload": encoded,
                },
                maxlen=10000,
                approximate=True,
            )
            if isinstance(message_id, bytes):
                message_id = message_id.decode("ascii")
        return DeliveryReceipt(event_id, message_id)


@lru_cache(maxsize=4)
def _configured(url: str) -> BrokerPublisher:
    client = Redis.from_url(
        url,
        socket_connect_timeout=3,
        socket_timeout=5,
        retry=Retry(NoBackoff(), 0),
        retry_on_timeout=False,
    )
    broker = RedisBroker(client=client)  # type: ignore[no-untyped-call]
    return BrokerPublisher(broker, client)


def queue_publisher() -> BrokerPublisher:
    try:
        url = os.environ.get("REDIS_URL", "")
        parsed = urlsplit(url)
        profile = os.environ.get("CIVICTRACE_ENV", "production")
        if profile not in {"production", "development", "test"}:
            raise ValueError
        allowed = parsed.scheme == "rediss" or (
            os.environ.get("CIVICTRACE_ENV") in {"development", "test"}
            and parsed.scheme == "redis"
            and parsed.hostname in {"localhost", "127.0.0.1", "::1", "redis"}
        )
        if (
            not url
            or not allowed
            or not parsed.hostname
            or parsed.fragment
            or parsed.query
            or len(url) > 4096
        ):
            raise ValueError
        return _configured(url)
    except Exception:
        raise delivery_unavailable() from None
