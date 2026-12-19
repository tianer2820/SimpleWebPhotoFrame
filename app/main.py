"""FastAPI application factory, routes, and security headers."""

from __future__ import annotations

import asyncio
import math
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from app.brightness import BrightnessError, BrightnessScheduler, set_brightness
from app.models import (
    BrightnessResponse,
    BrightnessTestRequest,
    DeleteResponse,
    FrameState,
    PhotoItem,
    PhotoPage,
    PhotoPatchRequest,
    RotateRequest,
    Settings,
)
from app.network import build_portal_url, render_qr_svg
from app.state import StateStore
from app.storage import (
    InvalidPhotoError,
    PhotoConflictError,
    PhotoNotFoundError,
    PhotoSecurityError,
    PhotoStorage,
    PhotoStorageError,
    PhotoTooLargeError,
)
from app.sync import SyncBroker

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


def _raise_http_for_storage(exc: PhotoStorageError) -> None:
    if isinstance(exc, PhotoNotFoundError):
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if isinstance(exc, PhotoConflictError):
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if isinstance(exc, PhotoTooLargeError):
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    if isinstance(exc, (PhotoSecurityError, InvalidPhotoError)):
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    raise HTTPException(status_code=500, detail=str(exc)) from exc


def create_app(
    photos_dir: Path,
    data_dir: Path,
    port: int = 8000,
    public_host: str | None = None,
) -> FastAPI:
    """Create and configure the Simple Photo Frame FastAPI application."""
    storage = PhotoStorage(photos_dir=photos_dir, thumbs_dir=Path(data_dir) / "thumbs")
    state = StateStore(data_dir=data_dir)
    sync = SyncBroker()
    brightness = BrightnessScheduler(state=state)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        watcher = asyncio.create_task(sync.watch_folder(storage))
        brightness_task = asyncio.create_task(brightness.run())
        try:
            yield
        finally:
            watcher.cancel()
            brightness_task.cancel()
            with suppress(asyncio.CancelledError):
                await watcher
            with suppress(asyncio.CancelledError):
                await brightness_task

    app = FastAPI(title="Simple Photo Frame", lifespan=lifespan)

    @app.middleware("http")
    async def add_security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        return response

    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/", include_in_schema=False)
    def serve_frame() -> FileResponse:
        return FileResponse(STATIC_DIR / "frame.html")

    @app.get("/portal", include_in_schema=False)
    def serve_portal() -> FileResponse:
        return FileResponse(STATIC_DIR / "portal.html")

    @app.get("/api/state", response_model=FrameState)
    def get_state() -> FrameState:
        titles = state.get_titles()
        photos = storage.list_photos(titles=titles)
        return FrameState(
            photos=photos,
            settings=state.get_settings(),
            portal_url=build_portal_url(port=port, public_host=public_host),
        )

    @app.get("/api/events")
    async def stream_events() -> StreamingResponse:
        return StreamingResponse(
            sync.subscribe(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )

    @app.get("/api/qr.svg")
    def get_qr_svg() -> Response:
        url = build_portal_url(port=port, public_host=public_host)
        svg_bytes = render_qr_svg(url)
        return Response(
            content=svg_bytes,
            media_type="image/svg+xml",
            headers={"Cache-Control": "no-cache"},
        )

    @app.get("/api/photos", response_model=list[PhotoItem])
    def list_photos() -> list[PhotoItem]:
        return storage.list_photos(titles=state.get_titles())

    @app.get("/api/photos/page", response_model=PhotoPage)
    def list_photos_page(
        page: int = Query(default=1, ge=1),
        page_size: int = Query(default=24, ge=1, le=200),
    ) -> PhotoPage:
        all_photos = storage.list_photos(titles=state.get_titles())
        total = len(all_photos)
        total_pages = max(1, math.ceil(total / page_size))
        current_page = min(page, total_pages)
        start = (current_page - 1) * page_size
        items = all_photos[start : start + page_size]
        return PhotoPage(
            items=items,
            page=current_page,
            page_size=page_size,
            total=total,
            total_pages=total_pages,
        )

    @app.post("/api/photos", response_model=list[PhotoItem])
    def upload_photos(files: list[UploadFile] = File(...)) -> list[PhotoItem]:
        if not files:
            raise HTTPException(status_code=400, detail="No files were provided.")

        uploaded: list[PhotoItem] = []
        try:
            for upload in files:
                try:
                    item = storage.save_upload(
                        upload.filename or "", upload.file
                    )
                    uploaded.append(item)
                finally:
                    upload.file.close()
        except PhotoStorageError as exc:
            if uploaded:
                sync.notify("upload")
            _raise_http_for_storage(exc)

        sync.notify("upload")
        return uploaded

    @app.get("/photos/{filename}")
    def serve_photo(filename: str) -> FileResponse:
        try:
            path = storage.resolve_photo_path(filename, must_exist=True)
            media_type = storage.media_type_for(path.name)
        except PhotoStorageError as exc:
            _raise_http_for_storage(exc)

        return FileResponse(
            path,
            media_type=media_type,
            headers={
                "Content-Disposition": "inline",
                "Cache-Control": "public, max-age=31536000, immutable",
            },
        )

    @app.get("/api/photos/{filename}/thumb")
    def serve_thumbnail(filename: str) -> FileResponse:
        try:
            thumb_path, media_type = storage.get_or_create_thumbnail(filename)
        except PhotoStorageError as exc:
            _raise_http_for_storage(exc)

        return FileResponse(
            thumb_path,
            media_type=media_type,
            headers={"Cache-Control": "public, max-age=31536000, immutable"},
        )

    @app.patch("/api/photos/{filename}", response_model=PhotoItem)
    def update_photo(filename: str, body: PhotoPatchRequest) -> PhotoItem:
        current_name = filename
        try:
            storage.resolve_photo_path(current_name, must_exist=True)
            if body.new_filename is not None:
                renamed = storage.rename_photo(current_name, body.new_filename)
                if renamed != current_name:
                    state.rename_title(current_name, renamed)
                    current_name = renamed

            if "title" in body.model_fields_set:
                title = state.set_title(current_name, body.title)
            else:
                title = state.get_title(current_name)

            item = storage.get_photo(current_name, title=title)
        except PhotoStorageError as exc:
            _raise_http_for_storage(exc)

        sync.notify("update")
        return item

    @app.post("/api/photos/{filename}/rotate", response_model=PhotoItem)
    def rotate_photo(filename: str, body: RotateRequest) -> PhotoItem:
        try:
            title = state.get_title(filename)
            item = storage.rotate_photo(filename, body.direction, title=title)
        except PhotoStorageError as exc:
            _raise_http_for_storage(exc)

        sync.notify("rotate")
        return item

    @app.delete("/api/photos/{filename}", response_model=DeleteResponse)
    def delete_photo(filename: str) -> DeleteResponse:
        try:
            storage.delete_photo(filename)
        except PhotoStorageError as exc:
            _raise_http_for_storage(exc)

        state.delete_title(filename)
        sync.notify("delete")
        return DeleteResponse(deleted=filename)

    @app.get("/api/settings", response_model=Settings)
    def get_settings() -> Settings:
        return state.get_settings()

    @app.put("/api/settings", response_model=Settings)
    def update_settings(settings: Settings) -> Settings:
        saved = state.update_settings(settings)
        sync.notify("settings")
        try:
            brightness.apply_current(force=saved.auto_brightness)
        except BrightnessError as exc:
            raise HTTPException(
                status_code=500,
                detail=f"Settings saved, but brightnessctl failed: {exc}",
            ) from exc
        return saved

    @app.post("/api/brightness/test", response_model=BrightnessResponse)
    def test_brightness(body: BrightnessTestRequest) -> BrightnessResponse:
        try:
            set_brightness(body.percent)
        except BrightnessError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        return BrightnessResponse(brightness=body.percent)

    return app
