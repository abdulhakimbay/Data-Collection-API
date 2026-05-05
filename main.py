"""FastAPI entrypoint for public-safe click tracking and lead delivery."""

from __future__ import annotations

import logging
import os
import re
from datetime import datetime
from urllib.parse import quote
from zoneinfo import ZoneInfo

import geoip2.database
from dotenv import load_dotenv
from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from models.event import BotContact, FormSubmit, MessengerClick
from services.logging import setup_logging
from services.planfix import (
    build_planfix_payload,
    send_bot_task_webhook,
    send_to_planfix,
)
from services.redis_client import get_next_click_id, init_redis
from services.sheets import (
    append_row_to_sheets,
    get_page_city_by_id,
    update_messenger_by_id,
)

load_dotenv()
setup_logging()

logger = logging.getLogger(__name__)

APP_TIMEZONE = ZoneInfo(os.getenv("APP_TIMEZONE", "Europe/Moscow"))
INT_CLICK_ID_RE = re.compile(r"\b(\d{4,7})\b")
VK_REF_RE = re.compile(r"ref[=:]\s*(\d{4,7})", re.IGNORECASE)

app = FastAPI(title="Data Collection API")

origins = [item.strip() for item in os.getenv("CORS_ORIGINS", "").split(",") if item.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

init_redis(logger=logger)


def _get_env_list(name: str, default: str = "") -> list[str]:
    """Purpose: Normalize a comma-separated environment variable into a clean list."""

    raw_value = os.getenv(name, default)
    return [item.strip() for item in raw_value.split(",") if item.strip()]


def _create_geoip_reader() -> geoip2.database.Reader | None:
    """Purpose: Create a GeoIP reader only when the database path is configured and valid."""

    geoip_path = os.getenv("GEOIP_DB_PATH")
    if not geoip_path or not os.path.exists(geoip_path):
        logger.info("geoip_disabled_or_missing")
        return None

    try:
        reader = geoip2.database.Reader(geoip_path)
        logger.info("geoip_loaded", extra={"path": geoip_path})
        return reader
    except Exception:
        logger.exception("geoip_load_failed", extra={"path": geoip_path})
        return None


def _build_vk_city_links() -> dict[str, str]:
    """Purpose: Load the VK city-to-link mapping once during startup."""

    city_links: dict[str, str] = {}
    for city_key in _get_env_list("VK_CITY_KEYS"):
        link = os.getenv(f"VK_LINK_{city_key}", "").strip()
        if link:
            city_links[city_key.lower()] = link
    return city_links


geoip_reader = _create_geoip_reader()
VK_CITY_LINKS = _build_vk_city_links()


def get_city_by_ip(ip_address: str) -> str:
    """Purpose: Resolve the city name for an IP address when GeoIP is available."""

    if not geoip_reader or not ip_address:
        return ""

    try:
        response = geoip_reader.city(ip_address)
        return response.city.name or ""
    except Exception:
        return ""


def _extract_click_id_from_text(text: str) -> str | None:
    """Purpose: Extract the last click ID-looking integer from free-form text."""

    if not text:
        return None

    click_ids = INT_CLICK_ID_RE.findall(text)
    return click_ids[-1] if click_ids else None


def _extract_telegram_click_id(text: str) -> str | None:
    """Purpose: Parse a Telegram `/start <click_id>` command."""

    parts = text.split(maxsplit=1)
    if len(parts) != 2 or parts[0] != "/start":
        return None
    return parts[1].strip() or None


def _extract_vk_click_id(text: str) -> str | None:
    """Purpose: Prefer a VK `ref` marker and then fall back to a generic click ID search."""

    match = VK_REF_RE.search(text)
    if match:
        return match.group(1)
    return _extract_click_id_from_text(text)


def _get_request_metadata(request: Request) -> tuple[str, str, str]:
    """Purpose: Collect request metadata once so each endpoint stays focused on business logic."""

    client_host = request.client.host if request.client else ""
    city = get_city_by_ip(client_host)
    user_agent = request.headers.get("user-agent", "")
    return client_host, city, user_agent


def _build_common_values(
    click_id: str,
    event_name: str,
    data: MessengerClick | FormSubmit,
    ip_address: str,
    city: str,
    user_agent: str,
) -> list[object]:
    """Purpose: Build a spreadsheet row using the shared column order for every tracking event."""

    timestamp = datetime.now(APP_TIMEZONE).strftime("%d.%m.%Y %H:%M:%S")

    return [
        click_id,
        timestamp,
        event_name,
        data.page_city,
        data.utm.source,
        data.utm.medium,
        data.utm.campaign,
        data.utm.content,
        data.utm.term,
        data.client.time_on_page_ms,
        ip_address,
        city,
        user_agent,
        data.client.referrer,
        "",
    ]


def _enqueue_click_row(
    background_tasks: BackgroundTasks,
    click_id: str,
    event_name: str,
    data: MessengerClick | FormSubmit,
    request_metadata: tuple[str, str, str],
) -> None:
    """Purpose: Queue spreadsheet persistence for a tracking event."""

    ip_address, city, user_agent = request_metadata
    row_values = _build_common_values(click_id, event_name, data, ip_address, city, user_agent)
    background_tasks.add_task(_append_row_in_background, row_values, click_id, event_name)


def _register_click_event(
    event_name: str,
    data: MessengerClick | FormSubmit,
    request: Request,
    background_tasks: BackgroundTasks,
    extra_log_fields: dict[str, object] | None = None,
) -> str:
    """Purpose: Generate a click ID, log the event, and schedule spreadsheet persistence."""

    request_metadata = _get_request_metadata(request)
    ip_address, _, _ = request_metadata
    click_id = get_next_click_id()

    log_payload: dict[str, object] = {
        "click_id": click_id,
        "page_city": data.page_city,
        "ip": ip_address,
    }
    if extra_log_fields:
        log_payload.update(extra_log_fields)

    logger.info(event_name, extra=log_payload)
    _enqueue_click_row(background_tasks, click_id, event_name, data, request_metadata)
    return click_id


def _append_row_in_background(values: list[object], click_id: str, event_name: str) -> None:
    """Purpose: Persist a spreadsheet row without blocking the API response."""

    try:
        success, result = append_row_to_sheets(values)
        if success:
            logger.info("sheets_append_ok", extra={"click_id": click_id, "event": event_name})
        else:
            logger.error(
                "sheets_append_failed",
                extra={"click_id": click_id, "event": event_name, "error": str(result)},
            )
    except Exception:
        logger.exception("sheets_append_exception", extra={"click_id": click_id, "event": event_name})


def _missing_setting_response(setting_name: str, log_event: str) -> JSONResponse:
    """Purpose: Return a consistent configuration error response for missing runtime settings."""

    logger.error(log_event)
    return JSONResponse(status_code=500, content={"ok": False, "error": f"{setting_name} not set"})


def _require_message_text(body: BotContact, log_event: str) -> str:
    """Purpose: Validate that a bot callback contains a non-empty message."""

    text = body.msg.strip()
    if text:
        return text

    logger.warning(log_event, extra={"task_id": body.task_id})
    raise HTTPException(status_code=400, detail="Empty payload")


async def _update_messenger_contact(
    body: BotContact,
    click_id: str,
    messenger: str,
    log_prefix: str,
    send_task_webhook: bool = False,
) -> dict[str, object]:
    """Purpose: Update the spreadsheet messenger column and run optional follow-up hooks."""

    success, result = update_messenger_by_id(click_id, messenger)
    if not success:
        if result == "ID not found":
            logger.warning(f"{log_prefix}_id_not_found", extra={"click_id": click_id})
            raise HTTPException(status_code=404, detail="ID not found")

        logger.error(f"{log_prefix}_update_failed", extra={"click_id": click_id, "error": result})
        raise HTTPException(status_code=500, detail=str(result))

    if send_task_webhook:
        await _send_task_webhook_if_needed(body, click_id, messenger)

    logger.info(f"{log_prefix}_updated", extra={"click_id": click_id, "messenger": messenger})
    return {"ok": True, "detail": "updated"}


async def _send_task_webhook_if_needed(body: BotContact, click_id: str, messenger: str) -> None:
    """Purpose: Notify Planfix when a bot message is linked to an existing task."""

    if body.task_id is None:
        return

    city_ok, city_result = get_page_city_by_id(click_id)
    if not city_ok:
        logger.warning(
            "bot_task_city_lookup_failed",
            extra={"click_id": click_id, "task_id": body.task_id, "messenger": messenger, "error": city_result},
        )
        return

    webhook_sent = await send_bot_task_webhook(str(body.task_id), str(city_result))
    if not webhook_sent:
        logger.warning(
            "bot_task_webhook_failed",
            extra={
                "click_id": click_id,
                "task_id": body.task_id,
                "messenger": messenger,
                "city": str(city_result).upper(),
            },
        )


@app.get("/health")
def health_check() -> dict[str, str]:
    """Purpose: Provide a lightweight health endpoint for uptime checks."""

    logger.debug("health_check")
    return {"status": "ok"}


@app.post("/events/telegram_click")
async def telegram_click(
    data: MessengerClick,
    request: Request,
    background_tasks: BackgroundTasks,
) -> dict[str, object] | JSONResponse:
    """Purpose: Track a Telegram click and return the deep link with the generated click ID."""

    click_id = _register_click_event("telegram_click", data, request, background_tasks)

    bot_username = os.getenv("TELEGRAM_BOT_USERNAME", "").strip()
    if not bot_username:
        return _missing_setting_response("TELEGRAM_BOT_USERNAME", "telegram_username_missing")

    telegram_link = f"https://t.me/{bot_username}?start={click_id}"
    logger.info("telegram_link_built", extra={"click_id": click_id})
    return {"ok": True, "tg_link": telegram_link}


@app.post("/bot/telegram")
async def bot_telegram(body: BotContact) -> dict[str, object]:
    """Purpose: Link a Telegram bot message back to the stored click record."""

    click_id = _extract_telegram_click_id(body.msg.strip())
    if not click_id:
        logger.warning("bot_telegram_bad_payload")
        raise HTTPException(status_code=400, detail="Bad payload: expected '/start <id>'")

    return await _update_messenger_contact(
        body=body,
        click_id=click_id,
        messenger="telegram",
        log_prefix="bot_telegram",
        send_task_webhook=True,
    )


@app.post("/events/whatsapp_click")
async def whatsapp_click(
    data: MessengerClick,
    request: Request,
    background_tasks: BackgroundTasks,
) -> dict[str, object] | JSONResponse:
    """Purpose: Track a WhatsApp click and return the prefilled message link."""

    click_id = _register_click_event("whatsapp_click", data, request, background_tasks)

    whatsapp_number = os.getenv("WHATSAPP_NUMBER", "").strip()
    if not whatsapp_number:
        return _missing_setting_response("WHATSAPP_NUMBER", "whatsapp_number_missing")

    prefill_text = quote(os.getenv("WHATSAPP_PREFILL_TEXT", ""))
    whatsapp_link = f"https://wa.me/{whatsapp_number}?text={prefill_text}{click_id}"

    logger.info("whatsapp_link_built", extra={"click_id": click_id})
    return {"ok": True, "wa_link": whatsapp_link}


@app.post("/bot/whatsapp")
async def bot_whatsapp(body: BotContact) -> dict[str, object]:
    """Purpose: Link a WhatsApp bot callback to the stored click record."""

    text = _require_message_text(body, "bot_whatsapp_empty_payload")
    click_id = _extract_click_id_from_text(text)
    if not click_id:
        logger.warning("bot_whatsapp_no_id", extra={"task_id": body.task_id, "message_length": len(text)})
        raise HTTPException(status_code=400, detail="click_id not found in text")

    return await _update_messenger_contact(
        body=body,
        click_id=click_id,
        messenger="whatsapp",
        log_prefix="bot_whatsapp",
        send_task_webhook=True,
    )


@app.post("/events/vk_click")
async def vk_click(
    data: MessengerClick,
    request: Request,
    background_tasks: BackgroundTasks,
) -> dict[str, object] | JSONResponse:
    """Purpose: Track a VK click and return the city-specific chat link."""

    click_id = _register_click_event("vk_click", data, request, background_tasks)
    page_city = data.page_city.strip().lower()
    base_link = VK_CITY_LINKS.get(page_city)
    if not base_link:
        logger.warning("vk_city_not_found", extra={"click_id": click_id, "page_city": page_city})
        return JSONResponse(
            status_code=400,
            content={"ok": False, "error": f"Unknown page_city: {page_city}"},
        )

    vk_link = f"{base_link}?ref={click_id}"
    logger.info("vk_link_built", extra={"click_id": click_id, "page_city": page_city})
    return {"ok": True, "vk_link": vk_link}


@app.post("/bot/vkontakte")
async def bot_vkontakte(body: BotContact) -> dict[str, object]:
    """Purpose: Link a VK bot callback to the stored click record."""

    text = _require_message_text(body, "bot_vkontakte_empty_payload")
    click_id = _extract_vk_click_id(text)
    if not click_id:
        logger.warning("bot_vkontakte_no_id", extra={"task_id": body.task_id, "message_length": len(text)})
        raise HTTPException(status_code=400, detail="click_id not found in text")

    return await _update_messenger_contact(
        body=body,
        click_id=click_id,
        messenger="vkontakte",
        log_prefix="bot_vkontakte",
    )


@app.post("/events/max_click")
async def max_click(
    data: MessengerClick,
    request: Request,
    background_tasks: BackgroundTasks,
) -> dict[str, object] | JSONResponse:
    """Purpose: Track a MAX click and return the outbound link with the click ID attached."""

    click_id = _register_click_event("max_click", data, request, background_tasks)

    max_link_base = os.getenv("MAX_LINK", "").strip()
    if not max_link_base:
        return _missing_setting_response("MAX_LINK", "max_link_missing")

    max_link = f"{max_link_base}?start={click_id}"
    logger.info("max_link_built", extra={"click_id": click_id})
    return {"ok": True, "max_link": max_link}


@app.post("/events/form_submit")
async def form_submit(
    data: FormSubmit,
    request: Request,
    background_tasks: BackgroundTasks,
) -> dict[str, bool]:
    """Purpose: Track a form submission and forward the lead to Planfix."""

    click_id = _register_click_event(
        "form_submit",
        data,
        request,
        background_tasks,
        extra_log_fields={"form_name": data.form.name},
    )

    payload = build_planfix_payload(
        name=data.form.name,
        phone=data.form.phone,
        page_city=data.page_city,
    )
    background_tasks.add_task(send_to_planfix, payload)
    logger.info("planfix_enqueued", extra={"click_id": click_id, "form_name": data.form.name})

    return {"ok": True}
