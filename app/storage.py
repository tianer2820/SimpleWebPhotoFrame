"""Secure local photo folder management, validation, rotation, and thumbnails."""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
import threading
from io import BytesIO
from pathlib import Path
from typing import BinaryIO
from urllib.parse import quote

from PIL import Image, ImageOps, UnidentifiedImageError

from app.models import PhotoItem, RotateDirection

ALLOWED_EXTENSIONS: dict[str, str] = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".gif": "image/gif",
}
ALLOWED_PIL_FORMATS: set[str] = {"JPEG", "PNG", "WEBP", "GIF"}
MAX_UPLOAD_BYTES: int = 50 * 1024 * 1024  # 50 MB
MAX_IMAGE_PIXELS: int = 50_000_000
THUMB_MAX_SIZE: tuple[int, int] = (480, 480)

Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS

_SAFE_STEM_RE = re.compile(r"[^A-Za-z0-9._ -]+")


class PhotoStorageError(Exception):
    """Base error for photo storage operations."""


class PhotoSecurityError(PhotoStorageError):
    """Raised when a filename or path violates folder containment rules."""


class PhotoNotFoundError(PhotoStorageError):
    """Raised when a requested photo does not exist."""


class PhotoConflictError(PhotoStorageError):
    """Raised when a target filename already exists."""


class InvalidPhotoError(PhotoStorageError):
    """Raised when an uploaded file is not a supported valid image."""


class PhotoTooLargeError(PhotoStorageError):
    """Raised when an uploaded file exceeds the size limit."""


class PhotoStorage:
    """Manages photos strictly within a single resolved directory."""

    def __init__(self, photos_dir: Path, thumbs_dir: Path) -> None:
        raw_photos = Path(photos_dir)
        raw_photos.mkdir(parents=True, exist_ok=True)
        self.photos_dir = raw_photos.resolve()

        raw_thumbs = Path(thumbs_dir)
        raw_thumbs.mkdir(parents=True, exist_ok=True)
        self.thumbs_dir = raw_thumbs.resolve()

        self._lock = threading.Lock()

    @staticmethod
    def validate_filename(filename: str) -> str:
        """Validate that a filename is a safe single-level supported image name."""
        if (
            not filename
            or filename.startswith(".")
            or "/" in filename
            or "\\" in filename
            or "\x00" in filename
            or ".." in filename
            or Path(filename).name != filename
        ):
            raise PhotoSecurityError("Invalid filename.")

        ext = Path(filename).suffix.lower()
        if ext not in ALLOWED_EXTENSIONS:
            raise PhotoSecurityError(
                f"Unsupported file extension '{ext or '(none)'}'. "
                f"Allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))}."
            )
        return filename

    def resolve_photo_path(self, filename: str, *, must_exist: bool = True) -> Path:
        """Resolve a photo path while strictly preventing symlinks and traversal."""
        self.validate_filename(filename)
        candidate = self.photos_dir / filename
        if candidate.is_symlink():
            raise PhotoSecurityError("Symlinks are not permitted in the photo folder.")

        resolved = candidate.resolve()
        if resolved.parent != self.photos_dir:
            raise PhotoSecurityError("Path escapes the photo folder.")

        if must_exist:
            if not candidate.exists() or not candidate.is_file():
                raise PhotoNotFoundError(f"Photo '{filename}' not found.")

        return resolved

    @staticmethod
    def media_type_for(filename: str) -> str:
        ext = Path(filename).suffix.lower()
        media_type = ALLOWED_EXTENSIONS.get(ext)
        if not media_type:
            raise PhotoSecurityError("Unsupported image type.")
        return media_type

    @staticmethod
    def _build_photo_item(
        name: str, stat_result: os.stat_result, title: str | None
    ) -> PhotoItem:
        version = f"{stat_result.st_mtime_ns}-{stat_result.st_size}"
        quoted = quote(name)
        return PhotoItem(
            filename=name,
            title=title,
            url=f"/photos/{quoted}?v={version}",
            thumb_url=f"/api/photos/{quoted}/thumb?v={version}",
            size_bytes=stat_result.st_size,
            modified_at=stat_result.st_mtime,
            version=version,
        )

    def _iter_photo_entries(self) -> list[tuple[str, os.stat_result]]:
        items: list[tuple[str, os.stat_result]] = []
        with os.scandir(self.photos_dir) as entries:
            for entry in entries:
                name = entry.name
                if name.startswith("."):
                    continue
                if entry.is_symlink():
                    continue
                if not entry.is_file(follow_symlinks=False):
                    continue
                if Path(name).suffix.lower() not in ALLOWED_EXTENSIONS:
                    continue
                try:
                    stat_result = entry.stat(follow_symlinks=False)
                except OSError:
                    continue
                items.append((name, stat_result))
        return items

    def list_photos(self, titles: dict[str, str] | None = None) -> list[PhotoItem]:
        """Return all valid photos in the folder, sorted newest first."""
        title_map = titles or {}
        entries = self._iter_photo_entries()
        entries.sort(key=lambda item: (-item[1].st_mtime_ns, item[0].lower()))
        return [
            self._build_photo_item(name, st, title_map.get(name))
            for name, st in entries
        ]

    def get_photo(self, filename: str, title: str | None = None) -> PhotoItem:
        """Return metadata for a single photo."""
        path = self.resolve_photo_path(filename, must_exist=True)
        st = path.stat()
        return self._build_photo_item(path.name, st, title)

    def snapshot(self) -> tuple[tuple[str, int, int], ...]:
        """Return a deterministic snapshot of (filename, mtime_ns, size) for change detection."""
        entries = self._iter_photo_entries()
        return tuple(
            sorted((name, st.st_mtime_ns, st.st_size) for name, st in entries)
        )

    @staticmethod
    def _sanitize_upload_filename(raw_name: str) -> tuple[str, str]:
        base = Path(raw_name.replace("\\", "/")).name.lstrip(".")
        if not base:
            raise InvalidPhotoError("Uploaded file is missing a filename.")
        ext = Path(base).suffix.lower()
        if ext not in ALLOWED_EXTENSIONS:
            raise InvalidPhotoError(
                f"Unsupported file format '{ext or '(none)'}'. "
                f"Allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))}."
            )
        stem = _SAFE_STEM_RE.sub("_", Path(base).stem).strip(" ._")
        if not stem:
            stem = "photo"
        stem = stem[:140]
        return stem, ext

    @staticmethod
    def _validate_image_bytes(data: bytes) -> None:
        if not data:
            raise InvalidPhotoError("Uploaded file is empty.")
        try:
            with Image.open(BytesIO(data)) as img:
                if img.format not in ALLOWED_PIL_FORMATS:
                    raise InvalidPhotoError(
                        f"Unsupported image payload format: {img.format}"
                    )
                img.verify()
        except InvalidPhotoError:
            raise
        except (
            Image.DecompressionBombError,
            UnidentifiedImageError,
            OSError,
            ValueError,
        ) as exc:
            raise InvalidPhotoError(f"Invalid or corrupted image file: {exc}") from exc

    def _next_available_name(self, stem: str, ext: str) -> str:
        candidate = f"{stem}{ext}"
        if not (self.photos_dir / candidate).exists():
            return candidate
        counter = 1
        while True:
            candidate = f"{stem}_{counter}{ext}"
            if not (self.photos_dir / candidate).exists():
                return candidate
            counter += 1

    def save_upload(
        self,
        original_filename: str,
        stream: BinaryIO,
        max_bytes: int | None = None,
    ) -> PhotoItem:
        """Validate and atomically store an uploaded image inside photos_dir."""
        limit = MAX_UPLOAD_BYTES if max_bytes is None else max_bytes
        stem, ext = self._sanitize_upload_filename(original_filename)

        chunks: list[bytes] = []
        total = 0
        while True:
            chunk = stream.read(65536)
            if not chunk:
                break
            total += len(chunk)
            if total > limit:
                raise PhotoTooLargeError(
                    f"File exceeds the {limit // (1024 * 1024) or 1} MB upload limit."
                )
            chunks.append(chunk)

        data = b"".join(chunks)
        self._validate_image_bytes(data)

        with self._lock:
            target_name = self._next_available_name(stem, ext)
            target_path = self.resolve_photo_path(target_name, must_exist=False)
            fd, tmp_name = tempfile.mkstemp(
                prefix=".tmp_upload_", suffix=ext, dir=str(self.photos_dir)
            )
            try:
                with os.fdopen(fd, "wb") as fh:
                    fh.write(data)
                os.replace(tmp_name, target_path)
            except Exception:
                if os.path.exists(tmp_name):
                    os.unlink(tmp_name)
                raise

        st = target_path.stat()
        return self._build_photo_item(target_name, st, None)

    def rename_photo(self, old_filename: str, new_filename: str) -> str:
        """Rename a photo inside photos_dir, preserving extension if omitted."""
        with self._lock:
            old_path = self.resolve_photo_path(old_filename, must_exist=True)
            cleaned = new_filename.strip()
            if not cleaned:
                raise PhotoSecurityError("New filename cannot be empty.")

            if Path(cleaned).suffix == "":
                cleaned = f"{cleaned}{old_path.suffix}"

            new_path = self.resolve_photo_path(cleaned, must_exist=False)
            if old_path.name == new_path.name:
                return old_path.name

            if new_path.exists() or new_path.is_symlink():
                raise PhotoConflictError(f"A photo named '{new_path.name}' already exists.")

            old_path.rename(new_path)
            return new_path.name

    def rotate_photo(
        self, filename: str, direction: RotateDirection, title: str | None = None
    ) -> PhotoItem:
        """EXIF-transpose and rotate a photo 90 degrees cw or ccw atomically."""
        angle = -90 if direction == "cw" else 90
        with self._lock:
            path = self.resolve_photo_path(filename, must_exist=True)
            ext = path.suffix.lower()

            with Image.open(path) as img:
                fmt = img.format
                if fmt not in ALLOWED_PIL_FORMATS:
                    raise InvalidPhotoError(f"Unsupported image format: {fmt}")
                transposed = ImageOps.exif_transpose(img)
                rotated = transposed.rotate(angle, expand=True)

                save_kwargs: dict[str, object] = {}
                if fmt == "JPEG":
                    if rotated.mode not in ("RGB", "L"):
                        rotated = rotated.convert("RGB")
                    save_kwargs = {"quality": 92, "optimize": True}
                elif fmt == "WEBP":
                    save_kwargs = {"quality": 90}

                fd, tmp_name = tempfile.mkstemp(
                    prefix=".tmp_rot_", suffix=ext, dir=str(self.photos_dir)
                )
                try:
                    with os.fdopen(fd, "wb") as fh:
                        rotated.save(fh, format=fmt, **save_kwargs)
                    os.replace(tmp_name, path)
                except Exception:
                    if os.path.exists(tmp_name):
                        os.unlink(tmp_name)
                    raise

            st = path.stat()
            return self._build_photo_item(path.name, st, title)

    def delete_photo(self, filename: str) -> None:
        """Delete a photo strictly inside photos_dir."""
        with self._lock:
            path = self.resolve_photo_path(filename, must_exist=True)
            path.unlink()

    def get_or_create_thumbnail(self, filename: str) -> tuple[Path, str]:
        """Return cached EXIF-transposed JPEG thumbnail path for a photo."""
        path = self.resolve_photo_path(filename, must_exist=True)
        st = path.stat()
        version = f"{st.st_mtime_ns}-{st.st_size}"
        digest = hashlib.sha256(f"{path.name}:{version}".encode("utf-8")).hexdigest()
        thumb_path = self.thumbs_dir / f"{digest}.jpg"
        if thumb_path.exists():
            return thumb_path, "image/jpeg"

        with Image.open(path) as img:
            transposed = ImageOps.exif_transpose(img)
            if transposed.mode in ("RGBA", "LA") or (
                transposed.mode == "P" and "transparency" in transposed.info
            ):
                rgba = transposed.convert("RGBA")
                background = Image.new("RGB", rgba.size, (24, 24, 27))
                background.paste(rgba, mask=rgba.split()[3])
                rgb = background
            elif transposed.mode != "RGB":
                rgb = transposed.convert("RGB")
            else:
                rgb = transposed.copy()

        rgb.thumbnail(THUMB_MAX_SIZE, Image.Resampling.LANCZOS)
        fd, tmp_name = tempfile.mkstemp(
            prefix=".tmp_thumb_", suffix=".jpg", dir=str(self.thumbs_dir)
        )
        try:
            with os.fdopen(fd, "wb") as fh:
                rgb.save(fh, format="JPEG", quality=82, optimize=True)
            os.replace(tmp_name, thumb_path)
        except Exception:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
            raise

        return thumb_path, "image/jpeg"
