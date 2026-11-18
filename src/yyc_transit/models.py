"""Pydantic models returned by tools. Keep them small: the LLM reads every field.

Every tool returns a *Result model with `meta`, so the model always knows how fresh the
data is and the attribution required by the Open Government Licence travels with it.
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from yyc_transit import ATTRIBUTION


class Meta(BaseModel):
    data_as_of: datetime | None = None
    is_stale: bool = Field(
        default=False, description="True if live data is too old to trust; say so to the user"
    )
    attribution: str = ATTRIBUTION


class Stop(BaseModel):
    stop_id: str
    stop_code: str | None = Field(default=None, description="Number posted at the stop")
    name: str
    lat: float
    lon: float
    distance_m: int | None = None
    routes: list[str] = Field(
        default=[],
        description='Routes that serve this stop: "3", or "Red Line (201)", "MAX Teal (MT)"',
    )


class StopsResult(BaseModel):
    stops: list[Stop]
    meta: Meta


class Arrival(BaseModel):
    route: str = Field(description='"3", or "Red Line (201)" for CTrain and MAX lines')
    headsign: str | None
    scheduled: datetime
    predicted: datetime | None = None
    delay_min: float | None = Field(default=None, description="Positive = late")
    status: Literal["live", "scheduled", "cancelled"]


class ArrivalsResult(BaseModel):
    stop_id: str
    stop_name: str
    arrivals: list[Arrival]
    meta: Meta


class Alert(BaseModel):
    header: str
    effect: str | None = None
    description: str | None = None
    routes: list[str] = Field(default=[], description='"3", or "Red Line (201)"')
    active_until: datetime | None = None


class AlertsResult(BaseModel):
    alerts: list[Alert]
    meta: Meta


class Vehicle(BaseModel):
    vehicle_id: str
    route: str
    headsign: str | None = None
    lat: float
    lon: float
    delay_min: float | None = Field(default=None, description="Positive = late")
    updated_at: datetime


class VehiclesResult(BaseModel):
    route: str
    total: int = Field(description="Vehicles on the route; the list may be capped")
    vehicles: list[Vehicle]
    meta: Meta


class Reliability(BaseModel):
    route: str
    window: str
    days_requested: int
    days_of_data: int
    observations: int = Field(description="Stop visits measured")
    on_time_pct: float | None = Field(
        default=None, description="Share of stop visits from 1 min early to 5 min late"
    )
    median_delay_min: float | None = None
    p90_delay_min: float | None = Field(default=None, description="9 in 10 visits are no later")
    enough_data: bool = Field(description="False: too little history to draw conclusions")


class ReliabilityResult(Reliability):
    meta: Meta


class ComparisonResult(BaseModel):
    routes: list[Reliability]
    meta: Meta
