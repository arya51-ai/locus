from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
PLACES_PATH = DATA / "places.json"
LAST_PATH = DATA / "last.json"


def _load(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return default


def _save(path: Path, payload: Any) -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2))


def list_places() -> list[dict[str, Any]]:
    places = _load(PLACES_PATH, [])
    return places if isinstance(places, list) else []


def add_place(name: str, lat: float, lon: float) -> dict[str, Any]:
    place = {
        "id": uuid.uuid4().hex[:10],
        "name": name.strip() or "Saved place",
        "lat": lat,
        "lon": lon,
        "saved_at": int(time.time()),
    }
    places = list_places()
    places.insert(0, place)
    _save(PLACES_PATH, places[:80])
    return place


def remove_place(place_id: str) -> bool:
    places = [p for p in list_places() if p.get("id") != place_id]
    existed = len(places) != len(list_places())
    _save(PLACES_PATH, places)
    return existed


def last_location() -> dict[str, Any] | None:
    data = _load(LAST_PATH, None)
    return data if isinstance(data, dict) else None


def save_last(lat: float, lon: float, label: str | None = None) -> None:
    _save(LAST_PATH, {"lat": lat, "lon": lon, "label": label, "at": int(time.time())})
