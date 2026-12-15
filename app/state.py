"""Thread-safe JSON persistence for slideshow settings and optional photo titles."""

from __future__ import annotations

import json
import os
import tempfile
import threading
from pathlib import Path

from app.models import Settings


class StateStore:
    """Persists slideshow settings and photo titles in a single JSON file."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = Path(data_dir).resolve()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.state_path = self.data_dir / "state.json"
        self._lock = threading.Lock()
        self._settings, self._titles = self._load_or_init()

    def _load_or_init(self) -> tuple[Settings, dict[str, str]]:
        if not self.state_path.exists():
            settings = Settings()
            titles: dict[str, str] = {}
            self._write_atomic(settings, titles)
            return settings, titles

        try:
            raw = self.state_path.read_text(encoding="utf-8")
            payload = json.loads(raw)
        except (OSError, json.JSONDecodeError) as exc:
            raise RuntimeError(
                f"Failed to load state file {self.state_path}: {exc}"
            ) from exc

        if not isinstance(payload, dict):
            raise RuntimeError(f"Invalid state format in {self.state_path}")

        settings = Settings.model_validate(payload.get("settings", {}))
        raw_titles = payload.get("titles", {})
        if not isinstance(raw_titles, dict):
            raise RuntimeError(f"Invalid titles map in {self.state_path}")

        titles: dict[str, str] = {}
        for key, value in raw_titles.items():
            if isinstance(key, str) and isinstance(value, str) and value.strip():
                titles[key] = value.strip()

        return settings, titles

    def _write_atomic(self, settings: Settings, titles: dict[str, str]) -> None:
        data = {
            "settings": settings.model_dump(),
            "titles": titles,
        }
        serialized = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
        fd, tmp_name = tempfile.mkstemp(
            prefix=".tmp_state_", suffix=".json", dir=str(self.data_dir)
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(serialized)
            os.replace(tmp_name, self.state_path)
        except Exception:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
            raise

    def get_settings(self) -> Settings:
        with self._lock:
            return self._settings.model_copy()

    def update_settings(self, settings: Settings) -> Settings:
        with self._lock:
            self._settings = settings.model_copy()
            self._write_atomic(self._settings, self._titles)
            return self._settings.model_copy()

    def get_titles(self) -> dict[str, str]:
        with self._lock:
            return dict(self._titles)

    def get_title(self, filename: str) -> str | None:
        with self._lock:
            return self._titles.get(filename)

    def set_title(self, filename: str, title: str | None) -> str | None:
        cleaned = title.strip() if title is not None else ""
        with self._lock:
            if cleaned:
                self._titles[filename] = cleaned
                result: str | None = cleaned
            else:
                self._titles.pop(filename, None)
                result = None
            self._write_atomic(self._settings, self._titles)
            return result

    def rename_title(self, old_name: str, new_name: str) -> None:
        if old_name == new_name:
            return
        with self._lock:
            if old_name in self._titles:
                self._titles[new_name] = self._titles.pop(old_name)
                self._write_atomic(self._settings, self._titles)

    def delete_title(self, filename: str) -> None:
        with self._lock:
            if filename in self._titles:
                self._titles.pop(filename)
                self._write_atomic(self._settings, self._titles)

    def prune_titles(self, valid_filenames: set[str]) -> None:
        with self._lock:
            stale = [k for k in self._titles if k not in valid_filenames]
            if not stale:
                return
            for key in stale:
                self._titles.pop(key, None)
            self._write_atomic(self._settings, self._titles)
