"""Planfix webhook helpers with shared retry handling."""

from __future__ import annotations

import asyncio
import logging
import os

import httpx

logger = logging.getLogger(__name__)

PLANFIX_WEBHOOK_URL = os.getenv("PLANFIX_WEBHOOK_URL", "").strip()
PLANFIX_BOT_TASK_WEBHOOK_URL = os.getenv("PLANFIX_BOT_TASK_WEBHOOK_URL", "").strip()
HTTP_TIMEOUT = float(os.getenv("PLANFIX_HTTP_TIMEOUT", "5"))
RETRIES = int(os.getenv("PLANFIX_RETRIES", "3"))
BACKOFF_BASE = float(os.getenv("PLANFIX_BACKOFF_BASE", "0.8"))


def build_planfix_payload(name: str, phone: str, page_city: str) -> dict[str, str]:
    """Purpose: Build the lead payload expected by the Planfix webhook."""

    return {
        "name": name,
        "phone": phone,
        "page_city": page_city,
    }


async def _post_json_with_retry(
    url: str,
    payload: dict[str, str],
    success_event: str,
    failure_event: str,
) -> bool:
    """Purpose: Send a JSON webhook with exponential backoff for transient failures."""

    if not url:
        logger.info("%s_skipped_no_url", success_event)
        return False

    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
        for attempt in range(1, RETRIES + 1):
            try:
                response = await client.post(
                    url,
                    json=payload,
                    headers={"Content-Type": "application/json"},
                )
                if response.status_code >= 400:
                    raise RuntimeError(f"HTTP {response.status_code}: {response.text}")

                logger.info(success_event, extra={"status": response.status_code, "payload_keys": sorted(payload)})
                return True
            except Exception as error:
                if attempt == RETRIES:
                    logger.exception(
                        failure_event,
                        extra={"attempts": attempt, "error": str(error), "payload_keys": sorted(payload)},
                    )
                    return False

                backoff = BACKOFF_BASE * (2 ** (attempt - 1))
                logger.warning(
                    f"{failure_event}_retry",
                    extra={"attempt": attempt, "backoff": backoff, "error": str(error)},
                )
                await asyncio.sleep(backoff)

    return False


async def send_to_planfix(payload: dict[str, str]) -> None:
    """Purpose: Deliver a lead payload to the main Planfix webhook."""

    await _post_json_with_retry(
        url=PLANFIX_WEBHOOK_URL,
        payload=payload,
        success_event="planfix_sent",
        failure_event="planfix_failed",
    )


async def send_bot_task_webhook(task_id: str, city: str) -> bool:
    """Purpose: Notify Planfix that a bot contact was matched to a task and city."""

    payload = {
        "task_id": task_id,
        "city": city.upper(),
    }
    return await _post_json_with_retry(
        url=PLANFIX_BOT_TASK_WEBHOOK_URL,
        payload=payload,
        success_event="planfix_bot_task_sent",
        failure_event="planfix_bot_task_failed",
    )
