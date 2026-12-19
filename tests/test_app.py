"""Focused tests for Simple Photo Frame storage, security, and API."""

from __future__ import annotations

import json
from io import BytesIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import storage as storage_mod
from app.main import create_app


def _make_image_bytes(
    fmt: str = "JPEG",
    size: tuple[int, int] = (120, 80),
    color: tuple[int, int, int] = (40, 120, 200),
    exif_orientation: int | None = None,
) -> bytes:
    buf = BytesIO()
    img = Image.new("RGB", size, color)
    kwargs: dict[str, object] = {}
    if exif_orientation is not None and fmt == "JPEG":
        exif = img.getexif()
        exif[274] = exif_orientation
        kwargs["exif"] = exif.tobytes()
    img.save(buf, format=fmt, **kwargs)
    return buf.getvalue()


@pytest.fixture()
def env(tmp_path: Path) -> tuple[TestClient, Path, Path]:
    photos_dir = tmp_path / "photos"
    data_dir = tmp_path / "data"
    app = create_app(
        photos_dir=photos_dir,
        data_dir=data_dir,
        port=8000,
        public_host="192.168.1.50",
    )
    with TestClient(app) as client:
        yield client, photos_dir, data_dir


def test_upload_list_serve_and_thumbnail(env: tuple[TestClient, Path, Path]) -> None:
    client, photos_dir, _ = env
    jpg_bytes = _make_image_bytes("JPEG", (160, 100))
    png_bytes = _make_image_bytes("PNG", (90, 90))

    res = client.post(
        "/api/photos",
        files=[
            ("files", ("sunset.jpg", jpg_bytes, "image/jpeg")),
            ("files", ("beach.png", png_bytes, "image/png")),
        ],
    )
    assert res.status_code == 200
    uploaded = res.json()
    assert len(uploaded) == 2
    assert (photos_dir / "sunset.jpg").is_file()
    assert (photos_dir / "beach.png").is_file()

    state_res = client.get("/api/state")
    assert state_res.status_code == 200
    state_data = state_res.json()
    assert state_data["portal_url"] == "http://192.168.1.50:8000/portal"
    names = {p["filename"] for p in state_data["photos"]}
    assert names == {"sunset.jpg", "beach.png"}

    img_res = client.get("/photos/sunset.jpg")
    assert img_res.status_code == 200
    assert img_res.headers["x-content-type-options"] == "nosniff"
    assert img_res.headers["content-type"].startswith("image/jpeg")

    thumb_res = client.get("/api/photos/sunset.jpg/thumb")
    assert thumb_res.status_code == 200
    assert thumb_res.headers["content-type"].startswith("image/jpeg")


def test_reject_invalid_and_oversized_uploads(
    env: tuple[TestClient, Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _, _ = env

    fake_jpg = client.post(
        "/api/photos",
        files=[("files", ("evil.jpg", b"<html><script>alert(1)</script></html>", "image/jpeg"))],
    )
    assert fake_jpg.status_code == 400

    bad_ext = client.post(
        "/api/photos",
        files=[("files", ("page.html", b"<html>hi</html>", "text/html"))],
    )
    assert bad_ext.status_code == 400

    monkeypatch.setattr(storage_mod, "MAX_UPLOAD_BYTES", 100)
    big_bytes = _make_image_bytes("JPEG", (200, 200))
    assert len(big_bytes) > 100
    oversized = client.post(
        "/api/photos",
        files=[("files", ("large.jpg", big_bytes, "image/jpeg"))],
    )
    assert oversized.status_code == 413


def test_folder_containment_and_symlink_rejection(
    env: tuple[TestClient, Path, Path], tmp_path: Path
) -> None:
    client, photos_dir, _ = env

    outside_img = tmp_path / "secret.jpg"
    outside_img.write_bytes(_make_image_bytes("JPEG"))

    symlink_path = photos_dir / "linked.jpg"
    symlink_path.symlink_to(outside_img)

    # Symlink must never appear in listings
    listed = client.get("/api/photos").json()
    assert [p["filename"] for p in listed] == []

    # Direct access, thumbnail, patch, rotate, delete on symlink must be rejected
    assert client.get("/photos/linked.jpg").status_code in (400, 404)
    assert client.get("/api/photos/linked.jpg/thumb").status_code in (400, 404)
    assert (
        client.patch("/api/photos/linked.jpg", json={"title": "hack"}).status_code
        in (400, 404)
    )
    assert (
        client.post("/api/photos/linked.jpg/rotate", json={"direction": "cw"}).status_code
        in (400, 404)
    )
    assert client.delete("/api/photos/linked.jpg").status_code in (400, 404)
    assert outside_img.exists()

    # Path traversal and hidden files must be rejected
    for bad_path in (
        "/photos/..%2Fsecret.jpg",
        "/photos/.hidden.jpg",
        "/photos/subdir%2Fa.jpg",
    ):
        assert client.get(bad_path).status_code in (400, 404)


def test_title_and_rename_behavior(env: tuple[TestClient, Path, Path]) -> None:
    client, photos_dir, _ = env
    client.post(
        "/api/photos",
        files=[
            ("files", ("first.jpg", _make_image_bytes("JPEG"), "image/jpeg")),
            ("files", ("second.jpg", _make_image_bytes("JPEG"), "image/jpeg")),
        ],
    )

    # Set optional title
    res = client.patch("/api/photos/first.jpg", json={"title": "  Mountain Sunset  "})
    assert res.status_code == 200
    assert res.json()["title"] == "Mountain Sunset"

    # Rename without extension preserves .jpg and migrates title
    res = client.patch("/api/photos/first.jpg", json={"new_filename": "alps"})
    assert res.status_code == 200
    assert res.json()["filename"] == "alps.jpg"
    assert res.json()["title"] == "Mountain Sunset"
    assert not (photos_dir / "first.jpg").exists()
    assert (photos_dir / "alps.jpg").exists()

    # Clear title
    res = client.patch("/api/photos/alps.jpg", json={"title": ""})
    assert res.status_code == 200
    assert res.json()["title"] is None

    # Rename collision returns 409
    conflict = client.patch("/api/photos/alps.jpg", json={"new_filename": "second.jpg"})
    assert conflict.status_code == 409


def test_rotate_updates_dimensions_and_version(
    env: tuple[TestClient, Path, Path]
) -> None:
    client, photos_dir, _ = env
    # 120x80 with EXIF orientation 6 (90° CW display -> 80x120 after exif_transpose)
    img_bytes = _make_image_bytes("JPEG", (120, 80), exif_orientation=6)
    upload = client.post(
        "/api/photos",
        files=[("files", ("portrait.jpg", img_bytes, "image/jpeg"))],
    ).json()[0]
    old_version = upload["version"]

    rot = client.post("/api/photos/portrait.jpg/rotate", json={"direction": "cw"})
    assert rot.status_code == 200
    rotated = rot.json()
    assert rotated["version"] != old_version

    with Image.open(photos_dir / "portrait.jpg") as img:
        # After exif_transpose (80x120) + 90° CW -> 120x80
        assert img.size == (120, 80)


def test_delete_removes_file_and_title(env: tuple[TestClient, Path, Path]) -> None:
    client, photos_dir, data_dir = env
    client.post(
        "/api/photos",
        files=[("files", ("temp.png", _make_image_bytes("PNG"), "image/png"))],
    )
    client.patch("/api/photos/temp.png", json={"title": "Temp Title"})

    res = client.delete("/api/photos/temp.png")
    assert res.status_code == 200
    assert res.json() == {"deleted": "temp.png"}
    assert not (photos_dir / "temp.png").exists()

    state_json = json.loads((data_dir / "state.json").read_text(encoding="utf-8"))
    assert "temp.png" not in state_json["titles"]


def test_settings_and_qr_svg(env: tuple[TestClient, Path, Path]) -> None:
    client, _, _ = env
    res = client.put(
        "/api/settings",
        json={
            "interval_seconds": 30,
            "order": "shuffle",
            "fit_mode": "cover",
            "clock_format": "12h",
            "show_qr": False,
        },
    )
    assert res.status_code == 200
    assert res.json()["interval_seconds"] == 30
    assert res.json()["show_qr"] is False

    bad = client.put(
        "/api/settings",
        json={
            "interval_seconds": 1,
            "order": "newest",
            "fit_mode": "fit",
            "clock_format": "24h",
            "show_qr": True,
        },
    )
    assert bad.status_code == 422

    qr = client.get("/api/qr.svg")
    assert qr.status_code == 200
    assert qr.headers["content-type"].startswith("image/svg+xml")
    assert "<svg" in qr.text

    assert client.get("/").status_code == 200
    assert client.get("/portal").status_code == 200


def test_overlay_position_and_scale_settings(
    env: tuple[TestClient, Path, Path]
) -> None:
    client, _, _ = env
    res = client.put(
        "/api/settings",
        json={
            "interval_seconds": 15,
            "order": "newest",
            "fit_mode": "fit",
            "clock_format": "24h",
            "show_qr": True,
            "clock_position": "top-center",
            "title_position": "bottom-center",
            "clock_scale": 150,
            "date_scale": 80,
            "title_scale": 125,
        },
    )
    assert res.status_code == 200
    data = res.json()
    assert data["clock_position"] == "top-center"
    assert data["title_position"] == "bottom-center"
    assert data["clock_scale"] == 150
    assert data["date_scale"] == 80
    assert data["title_scale"] == 125

    fetched = client.get("/api/settings").json()
    assert fetched == data

    bad_pos = client.put(
        "/api/settings",
        json={"clock_position": "center"},
    )
    assert bad_pos.status_code == 422

    for bad_scale in (40, 250):
        bad = client.put("/api/settings", json={"clock_scale": bad_scale})
        assert bad.status_code == 422


def test_legacy_state_json_loads_with_new_defaults(tmp_path: Path) -> None:
    photos_dir = tmp_path / "photos"
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    legacy_state = {
        "settings": {
            "interval_seconds": 20,
            "order": "oldest",
            "fit_mode": "cover",
            "clock_format": "12h",
            "show_qr": False,
        },
        "titles": {},
    }
    (data_dir / "state.json").write_text(json.dumps(legacy_state), encoding="utf-8")

    app = create_app(photos_dir=photos_dir, data_dir=data_dir)
    with TestClient(app) as client:
        settings = client.get("/api/settings").json()
        assert settings["interval_seconds"] == 20
        assert settings["clock_position"] == "bottom-left"
        assert settings["title_position"] == "bottom-right"
        assert settings["clock_scale"] == 100
        assert settings["date_scale"] == 100
        assert settings["title_scale"] == 100


def test_photos_pagination_endpoint(env: tuple[TestClient, Path, Path]) -> None:
    client, _, _ = env

    empty_page = client.get("/api/photos/page?page=1&page_size=24")
    assert empty_page.status_code == 200
    assert empty_page.json() == {
        "items": [],
        "page": 1,
        "page_size": 24,
        "total": 0,
        "total_pages": 1,
    }

    files = [
        ("files", (f"img_{i}.jpg", _make_image_bytes("JPEG"), "image/jpeg"))
        for i in range(5)
    ]
    assert client.post("/api/photos", files=files).status_code == 200

    p1 = client.get("/api/photos/page?page=1&page_size=2").json()
    assert p1["page"] == 1
    assert p1["page_size"] == 2
    assert p1["total"] == 5
    assert p1["total_pages"] == 3
    assert len(p1["items"]) == 2

    p3 = client.get("/api/photos/page?page=3&page_size=2").json()
    assert p3["page"] == 3
    assert len(p3["items"]) == 1

    clamped = client.get("/api/photos/page?page=99&page_size=2").json()
    assert clamped["page"] == 3
    assert len(clamped["items"]) == 1


def test_brightness_schedule_and_test_endpoint(
    env: tuple[TestClient, Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    from datetime import datetime
    from types import SimpleNamespace

    from app import brightness as brightness_mod

    # Normal window: 07:00 -> 21:00
    assert brightness_mod.is_daytime(datetime(2026, 1, 1, 7, 0), "07:00", "21:00")
    assert brightness_mod.is_daytime(datetime(2026, 1, 1, 20, 59), "07:00", "21:00")
    assert not brightness_mod.is_daytime(datetime(2026, 1, 1, 21, 0), "07:00", "21:00")
    assert not brightness_mod.is_daytime(datetime(2026, 1, 1, 6, 59), "07:00", "21:00")

    # Overnight day window: 20:00 -> 06:00
    assert brightness_mod.is_daytime(datetime(2026, 1, 1, 23, 30), "20:00", "06:00")
    assert brightness_mod.is_daytime(datetime(2026, 1, 1, 5, 59), "20:00", "06:00")
    assert not brightness_mod.is_daytime(datetime(2026, 1, 1, 12, 0), "20:00", "06:00")

    calls: list[list[str]] = []

    def fake_run(cmd: list[str], **_: object) -> SimpleNamespace:
        calls.append(cmd)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(brightness_mod.subprocess, "run", fake_run)

    client, _, _ = env
    res = client.post("/api/brightness/test", json={"percent": 75})
    assert res.status_code == 200
    assert res.json() == {"brightness": 75}
    assert calls[-1] == ["brightnessctl", "set", "75%"]

    assert client.post("/api/brightness/test", json={"percent": 101}).status_code == 422
    assert client.post("/api/brightness/test", json={"percent": -1}).status_code == 422

    # Saving settings with auto_brightness enabled triggers brightnessctl
    saved = client.put(
        "/api/settings",
        json={
            "auto_brightness": True,
            "day_start": "08:30",
            "night_start": "22:15",
            "day_brightness": 90,
            "night_brightness": 15,
        },
    )
    assert saved.status_code == 200
    s_data = saved.json()
    assert s_data["auto_brightness"] is True
    assert s_data["day_start"] == "08:30"
    assert s_data["night_start"] == "22:15"
    assert s_data["day_brightness"] == 90
    assert s_data["night_brightness"] == 15
    assert calls[-1][0:2] == ["brightnessctl", "set"]

    # Invalid time format rejected
    assert client.put("/api/settings", json={"day_start": "25:00"}).status_code == 422

    # Explicit error surfaced when brightnessctl fails
    def fail_run(*_: object, **__: object) -> SimpleNamespace:
        return SimpleNamespace(returncode=1, stdout="", stderr="Permission denied")

    monkeypatch.setattr(brightness_mod.subprocess, "run", fail_run)
    err_res = client.post("/api/brightness/test", json={"percent": 40})
    assert err_res.status_code == 500
    assert "Permission denied" in err_res.json()["detail"]
