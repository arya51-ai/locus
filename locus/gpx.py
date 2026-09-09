from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from dataclasses import dataclass


@dataclass
class TrackPoint:
    lat: float
    lon: float
    seconds: float | None = None


def parse_gpx(text: str) -> list[TrackPoint]:
    root = ET.fromstring(text)
    ns = ""
    if root.tag.startswith("{"):
        ns = root.tag.split("}")[0] + "}"

    points: list[TrackPoint] = []
    for tag in ("trkpt", "rtept", "wpt"):
        for el in root.iter(f"{ns}{tag}"):
            try:
                lat = float(el.attrib["lat"])
                lon = float(el.attrib["lon"])
            except (KeyError, ValueError):
                continue
            time_el = el.find(f"{ns}time")
            seconds = None
            if time_el is not None and time_el.text:
                seconds = _parse_iso_seconds(time_el.text.strip())
            points.append(TrackPoint(lat=lat, lon=lon, seconds=seconds))
        if points:
            break
    return points


def interpolate_route(points: list[TrackPoint], speed_mps: float = 8.0) -> list[tuple[float, float, float]]:
    """Return (lat, lon, wait_seconds) steps along the route."""
    if len(points) < 2:
        return [(p.lat, p.lon, 0.5) for p in points]

    timed = all(p.seconds is not None for p in points)
    steps: list[tuple[float, float, float]] = []
    for i, point in enumerate(points):
        if i == 0:
            steps.append((point.lat, point.lon, 0.25))
            continue
        prev = points[i - 1]
        if timed and point.seconds is not None and prev.seconds is not None:
            wait = max(0.15, min(30.0, point.seconds - prev.seconds))
        else:
            dist = haversine_m(prev.lat, prev.lon, point.lat, point.lon)
            wait = max(0.15, min(8.0, dist / max(speed_mps, 0.5)))
        steps.append((point.lat, point.lon, wait))
    return steps


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlmb = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(a)))


def offset_latlon(lat: float, lon: float, north_m: float, east_m: float) -> tuple[float, float]:
    dlat = north_m / 111_320.0
    dlon = east_m / (111_320.0 * max(0.2, math.cos(math.radians(lat))))
    return lat + dlat, lon + dlon


def _parse_iso_seconds(value: str) -> float | None:
    try:
        from datetime import datetime

        text = value.replace("Z", "+00:00")
        return datetime.fromisoformat(text).timestamp()
    except ValueError:
        return None
