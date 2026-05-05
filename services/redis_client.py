"""Redis helpers for generating stable click IDs."""

from __future__ import annotations

import logging
import os
import uuid

try:
    import redis  # type: ignore
except ImportError:
    redis = None

_redis_client: "redis.Redis | None" = None  # type: ignore[name-defined]
CLICK_COUNTER_KEY = os.getenv("CLICK_COUNTER_KEY", "click_id_counter")


def init_redis(logger: logging.Logger | None = None) -> None:
    """Purpose: Initialize the shared Redis client used for click ID generation."""

    global _redis_client

    if redis is None:
        if logger:
            logger.error("redis_package_missing")
        _redis_client = None
        return

    host = os.getenv("REDIS_HOST", "127.0.0.1")
    port = int(os.getenv("REDIS_PORT", "6379"))
    db = int(os.getenv("REDIS_DB", "0"))

    try:
        client = redis.Redis(host=host, port=port, db=db, decode_responses=True)
        client.setnx(CLICK_COUNTER_KEY, 999)
        client.ping()
        _redis_client = client
        if logger:
            logger.info("redis_connected", extra={"host": host, "port": port, "db": db})
    except Exception as error:
        _redis_client = None
        if logger:
            logger.error("redis_connection_failed", extra={"error": str(error)})


def get_next_click_id(strict: bool = False) -> str:
    """Purpose: Return the next click ID from Redis or fall back to a short UUID."""

    if _redis_client is not None:
        try:
            return str(_redis_client.incr(CLICK_COUNTER_KEY))
        except Exception:
            pass

    if strict:
        raise RuntimeError("Redis is not available for click_id generation")

    return uuid.uuid4().hex[:12]
