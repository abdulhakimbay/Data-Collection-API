"""Pydantic models used by the tracking API."""

from __future__ import annotations

from pydantic import BaseModel, Field


class UTM(BaseModel):
    """Purpose: Hold UTM parameters captured on the landing page."""

    source: str = ""
    medium: str = ""
    campaign: str = ""
    content: str = ""
    term: str = ""


class ClientInfo(BaseModel):
    """Purpose: Store client-side metadata sent by the frontend."""

    time_on_page_ms: int = 0
    referrer: str = ""


class TrackingEventBase(BaseModel):
    """Purpose: Share the common tracking fields used by click and form events."""

    page_city: str = ""
    utm: UTM = Field(default_factory=UTM)
    client: ClientInfo = Field(default_factory=ClientInfo)


class FormData(BaseModel):
    """Purpose: Represent the lead data submitted through a form."""

    name: str
    phone: str


class MessengerClick(TrackingEventBase):
    """Purpose: Represent a messenger click event sent by the frontend."""


class FormSubmit(TrackingEventBase):
    """Purpose: Represent a form submission event sent by the frontend."""

    form: FormData


class BotContact(BaseModel):
    """Purpose: Represent a messenger callback received from a bot integration."""

    msg: str
    task_id: int | None = None
