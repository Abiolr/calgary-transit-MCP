"""Pydantic models returned by tools. Keep them small: the LLM reads every field."""

from datetime import datetime

from pydantic import BaseModel, Field

from yyc_transit import ATTRIBUTION


class Meta(BaseModel):
    data_as_of: datetime | None = None
    is_stale: bool = False
    attribution: str = ATTRIBUTION


class Stop(BaseModel):
    stop_id: str
    name: str
    lat: float
    lon: float
    distance_m: int | None = None


class Arrival(BaseModel):
    route: str
    headsign: str
    scheduled: datetime
    predicted: datetime | None = None
    delay_min: float | None = Field(default=None, description="Positive = late")


class Alert(BaseModel):
    header: str
    description: str | None = None
    routes: list[str] = []
    active_until: datetime | None = None


class Vehicle(BaseModel):
    vehicle_id: str
    route: str
    lat: float
    lon: float
    updated_at: datetime


class Reliability(BaseModel):
    route: str
    window: str
    days_of_data: int
    observations: int
    on_time_pct: float = Field(description="Share of stop visits within on-time threshold")
    median_delay_min: float
    p90_delay_min: float
