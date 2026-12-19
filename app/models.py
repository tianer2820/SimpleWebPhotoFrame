"""Pydantic schemas for the Simple Photo Frame API and state."""

from typing import Literal

from pydantic import BaseModel, Field

OrderMode = Literal["newest", "oldest", "name", "shuffle"]
FitMode = Literal["fit", "cover"]
ClockFormat = Literal["12h", "24h"]
RotateDirection = Literal["cw", "ccw"]
OverlayPosition = Literal[
    "top-left",
    "top-center",
    "top-right",
    "bottom-left",
    "bottom-center",
    "bottom-right",
]


class Settings(BaseModel):
    """Slideshow and display configuration."""

    interval_seconds: int = Field(default=10, ge=3, le=3600)
    order: OrderMode = "newest"
    fit_mode: FitMode = "fit"
    clock_format: ClockFormat = "24h"
    show_qr: bool = True
    clock_position: OverlayPosition = "bottom-left"
    title_position: OverlayPosition = "bottom-right"
    clock_scale: int = Field(default=100, ge=50, le=200)
    date_scale: int = Field(default=100, ge=50, le=200)
    title_scale: int = Field(default=100, ge=50, le=200)
    auto_brightness: bool = False
    day_start: str = Field(
        default="07:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$"
    )
    night_start: str = Field(
        default="21:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$"
    )
    day_brightness: int = Field(default=80, ge=0, le=100)
    night_brightness: int = Field(default=20, ge=0, le=100)


class PhotoItem(BaseModel):
    """Unified representation of a photo returned by all photo endpoints."""

    filename: str
    title: str | None = None
    url: str
    thumb_url: str
    size_bytes: int
    modified_at: float
    version: str


class FrameState(BaseModel):
    """Complete snapshot consumed by the frame and management portal."""

    photos: list[PhotoItem]
    settings: Settings
    portal_url: str


class PhotoPatchRequest(BaseModel):
    """Request body for updating a photo's title and/or filename."""

    title: str | None = Field(default=None, max_length=200)
    new_filename: str | None = Field(default=None, max_length=180)


class RotateRequest(BaseModel):
    """Request body for rotating a photo 90 degrees."""

    direction: RotateDirection


class DeleteResponse(BaseModel):
    """Response returned after deleting a photo."""

    deleted: str


class PhotoPage(BaseModel):
    """Paginated photo list for the management portal."""

    items: list[PhotoItem]
    page: int
    page_size: int
    total: int
    total_pages: int


class BrightnessTestRequest(BaseModel):
    """Request body for testing a screen brightness level."""

    percent: int = Field(ge=0, le=100)


class BrightnessResponse(BaseModel):
    """Response returned after applying a screen brightness level."""

    brightness: int
