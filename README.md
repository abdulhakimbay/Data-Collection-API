# Data Collection API

This project is a FastAPI service that tracks landing-page interactions and forwards lead data to external systems.

It was built for a specific business workflow used by a hair transplant clinic network. Because of that, some parts of the behavior are intentionally business-specific rather than framework-generic.

## Important Context

This codebase is public-safe, but it is not plug-and-play as-is.

- The repository uses placeholder values in `.env` and `data/service-account-key.json`.
- The lead flow is designed around a Google Sheets log plus CRM delivery to Planfix.
- Without proper Planfix setup, form submissions and bot-related follow-up flows will not work correctly.
- Messenger callbacks also expect a workflow where click IDs are later matched back to CRM or bot activity.

If you want to reuse this project in another business domain, plan to adapt the payloads, webhook logic, city mappings, and CRM integration rules.

## What The Service Does

The API handles several event types:

- Messenger click tracking for Telegram, WhatsApp, VK, and MAX
- Form submission tracking
- Google Sheets row creation for saved events
- Messenger callback processing to attach the final messenger source to an existing click record
- Optional Planfix webhook delivery for leads and bot-task updates
- Optional GeoIP city lookup
- Redis-based click ID generation with UUID fallback

## Architecture Overview

- `main.py`: FastAPI app, route handlers, shared event flow
- `models/event.py`: Pydantic request models
- `services/sheets.py`: Google Sheets integration
- `services/planfix.py`: Planfix webhook delivery with retry logic
- `services/redis_client.py`: Click ID generation through Redis
- `services/logging.py`: Logging setup

## Requirements

- Python 3.11+
- Redis, if you want sequential click IDs
- A Google service account with access to the target spreadsheet
- A configured Planfix instance, if you want the original business workflow to work correctly

## Environment Variables

The repository includes a sanitized `.env` template. Replace all placeholder values before running the service.

Key settings:

- `APP_TIMEZONE`: Application timezone used for timestamps
- `GEOIP_DB_PATH`: Path to the GeoIP database
- `SHEETS_ID`: Google Sheets document ID
- `SHEET_NAME`: Target sheet name
- `GOOGLE_SERVICE_ACCOUNT_FILE`: Path to the service account JSON file
- `CORS_ORIGINS`: Comma-separated list of allowed origins
- `PLANFIX_WEBHOOK_URL`: Main Planfix webhook for form leads
- `PLANFIX_BOT_TASK_WEBHOOK_URL`: Planfix webhook for bot-task updates
- `TELEGRAM_BOT_USERNAME`: Telegram bot username used to build deep links
- `WHATSAPP_NUMBER`: Target WhatsApp number
- `WHATSAPP_PREFILL_TEXT`: Prefilled WhatsApp message prefix
- `REDIS_HOST`, `REDIS_PORT`, `REDIS_DB`: Redis connection settings
- `VK_CITY_KEYS` and `VK_LINK_<CITY>`: Mapping from city names to VK chat links
- `MAX_LINK`: Base MAX messenger link

## Setup

1. Create and activate a virtual environment.
2. Install dependencies:

```bash
pip install -r requirements.txt
```

3. Replace placeholder values in `.env`.
4. Replace the placeholder service account in `data/service-account-key.json`.
5. Make sure the Google service account has access to the target spreadsheet.
6. Start Redis if you want sequential numeric click IDs.
7. Configure Planfix webhooks if you need the original CRM workflow.

## Run Locally

```bash
uvicorn main:app --reload
```

Default health check:

```text
GET /health
```

## Main Endpoints

Tracking endpoints:

- `POST /events/telegram_click`
- `POST /events/whatsapp_click`
- `POST /events/vk_click`
- `POST /events/max_click`
- `POST /events/form_submit`

Bot callback endpoints:

- `POST /bot/telegram`
- `POST /bot/whatsapp`
- `POST /bot/vkontakte`

## Business-Specific Notes

This implementation assumes a workflow like this:

1. A user clicks a messenger or submits a form on a landing page.
2. The service generates a click ID.
3. The event is stored in Google Sheets.
4. The click ID is passed through messenger links or bot messages.
5. A later bot callback or CRM event links the conversation back to the original click.
6. Planfix receives lead or task updates.

That flow is useful for the original clinic network, but it may not match another company's sales funnel.

In particular:

- `page_city` is treated as an important business field
- VK routing is city-based
- Bot callbacks are used to enrich existing click records
- Planfix is part of the expected source-of-truth workflow

## Public Repository Notes

Sensitive values have been removed from the repository:

- `.env` contains placeholders only
- `data/service-account-key.json` contains placeholders only
- `.gitignore` excludes local secret files

Before deploying, replace placeholder values with real credentials stored securely in your environment.

## Limitations

- Without Redis, the service falls back to short UUID-based click IDs instead of sequential numeric IDs.
- Without GeoIP data, city lookup by IP is disabled.
- Without Google Sheets access, event persistence will fail.
- Without Planfix, the original business process will be only partially functional.

## License / Reuse

Reuse is possible, but this project should be treated as a tailored integration example rather than a ready-made generic SDK or CRM connector.
