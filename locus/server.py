from __future__ import annotations

import argparse
import json
import logging
import os
import socket
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from . import __version__
from .device import DeviceManager
from .gpx import interpolate_route, offset_latlon, parse_gpx
from .places import add_place, last_location, list_places, remove_place, save_last
from .window import open_ui

log = logging.getLogger("locus")
STATIC = Path(__file__).resolve().parent / "static"
HOST = "127.0.0.1"
DEFAULT_PORT = 8765
USER_AGENT = f"Locus/{__version__} (ios-location-sim; +https://localhost)"


def _json_body(handler: BaseHTTPRequestHandler) -> dict[str, Any]:
    length = int(handler.headers.get("Content-Length") or 0)
    raw = handler.rfile.read(length) if length else b"{}"
    if not raw:
        return {}
    return json.loads(raw.decode("utf-8"))


class LocusApp:
    def __init__(self, demo: bool) -> None:
        self.device = DeviceManager(demo=demo)
        self.device.start()
        self._motion = {"active": False, "nx": 0.0, "ny": 0.0, "speed": 1.4}
        self._route_stop = threading.Event()
        self._route_thread: threading.Thread | None = None
        threading.Thread(target=self._motion_loop, name="locus-motion", daemon=True).start()

    def state(self) -> dict[str, Any]:
        snap = self.device.snapshot()
        snap["version"] = __version__
        snap["places"] = list_places()
        snap["motion"] = dict(self._motion)
        return snap

    def set_location(self, lat: float, lon: float, label: str | None = None) -> dict[str, Any]:
        self._stop_route()
        result = self.device.set_location(float(lat), float(lon), label)
        save_last(float(lat), float(lon), label)
        return result

    def clear(self) -> dict[str, Any]:
        self._stop_route()
        self._motion.update({"active": False, "nx": 0.0, "ny": 0.0})
        return self.device.clear_location()

    def nudge(self, nx: float, ny: float, speed: float) -> dict[str, Any]:
        active = (nx * nx + ny * ny) ** 0.5 > 0.08
        self._motion.update({"active": active, "nx": nx, "ny": ny, "speed": max(0.4, min(35.0, speed))})
        if active:
            snap = self.device.snapshot()
            if snap.get("lat") is None:
                last = last_location() or {"lat": 40.7580, "lon": -73.9855}
                self.set_location(last["lat"], last["lon"], "Walk start")
        return self.state()

    def play_gpx(self, text: str, speed: float = 8.0) -> dict[str, Any]:
        points = parse_gpx(text)
        if not points:
            raise ValueError("No track points in that GPX file.")
        steps = interpolate_route(points, speed_mps=speed)
        self._stop_route()
        self._route_stop.clear()
        self._route_thread = threading.Thread(target=self._play_steps, args=(steps,), daemon=True)
        self._route_thread.start()
        first = steps[0]
        return {"ok": True, "points": len(steps), "lat": first[0], "lon": first[1]}

    def search(self, query: str) -> list[dict[str, Any]]:
        q = query.strip()
        if not q:
            return []
        url = "https://nominatim.openstreetmap.org/search?" + urllib.parse.urlencode(
            {"q": q, "format": "jsonv2", "limit": 8, "addressdetails": 1}
        )
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=12) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        results = []
        for item in payload:
            results.append(
                {
                    "name": item.get("display_name") or q,
                    "lat": float(item["lat"]),
                    "lon": float(item["lon"]),
                    "kind": item.get("type") or item.get("class") or "place",
                }
            )
        return results

    def _play_steps(self, steps: list[tuple[float, float, float]]) -> None:
        for lat, lon, wait in steps:
            if self._route_stop.is_set():
                return
            try:
                self.device.set_location(lat, lon, "GPX route")
                save_last(lat, lon, "GPX route")
            except Exception as exc:
                log.warning("route point failed: %s", exc)
                return
            time.sleep(wait)

    def _stop_route(self) -> None:
        self._route_stop.set()

    def _motion_loop(self) -> None:
        while True:
            time.sleep(0.28)
            motion = dict(self._motion)
            if not motion.get("active"):
                continue
            snap = self.device.snapshot()
            lat, lon = snap.get("lat"), snap.get("lon")
            if lat is None or lon is None:
                continue
            # Screen joystick: +y is north, +x is east.
            north = -float(motion["ny"]) * float(motion["speed"]) * 0.28
            east = float(motion["nx"]) * float(motion["speed"]) * 0.28
            nlat, nlon = offset_latlon(float(lat), float(lon), north, east)
            try:
                self.device.set_location(nlat, nlon, snap.get("label") or "Walk")
                save_last(nlat, nlon, "Walk")
            except Exception as exc:
                log.debug("nudge failed: %s", exc)


APP: LocusApp | None = None


class Handler(BaseHTTPRequestHandler):
    server_version = f"Locus/{__version__}"

    def log_message(self, fmt: str, *args: Any) -> None:
        log.info("%s %s", self.address_string(), fmt % args)

    def _send(self, code: int, body: bytes, content_type: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, code: int, payload: Any) -> None:
        self._send(code, json.dumps(payload).encode("utf-8"), "application/json; charset=utf-8")

    def do_GET(self) -> None:  # noqa: N802
        path = urllib.parse.urlparse(self.path).path
        query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        assert APP is not None
        if path in {"/", "/index.html"}:
            self._send(200, (STATIC / "index.html").read_bytes(), "text/html; charset=utf-8")
            return
        if path.startswith("/static/"):
            rel = path[len("/static/") :]
            file = STATIC / rel
            if file.is_file() and STATIC in file.resolve().parents:
                ctype = {
                    ".css": "text/css; charset=utf-8",
                    ".js": "text/javascript; charset=utf-8",
                    ".svg": "image/svg+xml",
                    ".png": "image/png",
                }.get(file.suffix, "application/octet-stream")
                self._send(200, file.read_bytes(), ctype)
                return
            self._send(404, b"missing", "text/plain")
            return
        if path in {"/api/state", "/api/devices"}:
            self._send_json(200, APP.state())
            return
        if path == "/api/places":
            self._send_json(200, {"places": list_places()})
            return
        if path == "/api/search":
            q = (query.get("q") or [""])[0]
            try:
                self._send_json(200, {"results": APP.search(q)})
            except Exception as exc:
                self._send_json(502, {"error": f"Search failed: {exc}"})
            return
        self._send(404, b"not found", "text/plain")

    def do_POST(self) -> None:  # noqa: N802
        path = urllib.parse.urlparse(self.path).path
        assert APP is not None
        try:
            if path == "/api/location":
                body = _json_body(self)
                result = APP.set_location(body["lat"], body["lon"], body.get("label"))
                self._send_json(200, result)
                return
            if path == "/api/clear":
                self._send_json(200, APP.clear())
                return
            if path == "/api/nudge":
                body = _json_body(self)
                self._send_json(
                    200,
                    APP.nudge(float(body.get("nx") or 0), float(body.get("ny") or 0), float(body.get("speed") or 1.4)),
                )
                return
            if path == "/api/developer-mode":
                self._send_json(200, APP.device.request_developer_mode())
                return
            if path == "/api/places":
                body = _json_body(self)
                place = add_place(body.get("name") or "Saved place", float(body["lat"]), float(body["lon"]))
                self._send_json(200, {"place": place, "places": list_places()})
                return
            if path == "/api/gpx":
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length)
                ctype = self.headers.get("Content-Type", "")
                text = raw.decode("utf-8", errors="replace")
                if "multipart/" in ctype:
                    text = _extract_multipart_text(raw, self.headers.get("Content-Type", ""))
                speed = 8.0
                parsed = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                if parsed.get("speed"):
                    speed = float(parsed["speed"][0])
                self._send_json(200, APP.play_gpx(text, speed=speed))
                return
            self._send(404, b"not found", "text/plain")
        except Exception as exc:
            log.exception("POST %s failed", path)
            self._send_json(400, {"error": str(exc)})

    def do_DELETE(self) -> None:  # noqa: N802
        path = urllib.parse.urlparse(self.path).path
        if path.startswith("/api/places/"):
            place_id = path.rsplit("/", 1)[-1]
            remove_place(place_id)
            self._send_json(200, {"ok": True, "places": list_places()})
            return
        self._send(404, b"not found", "text/plain")


def _extract_multipart_text(raw: bytes, content_type: str) -> str:
    if "boundary=" not in content_type:
        return raw.decode("utf-8", errors="replace")
    boundary = content_type.split("boundary=", 1)[1].strip().strip('"').encode()
    parts = raw.split(b"--" + boundary)
    for part in parts:
        if b"filename=" in part or b"name=" in part:
            _, _, body = part.partition(b"\r\n\r\n")
            return body.rstrip(b"\r\n").decode("utf-8", errors="replace")
    return raw.decode("utf-8", errors="replace")


def find_port(preferred: int) -> tuple[int, bool]:
    """Return (port, already_ours)."""
    if _port_open(preferred) and _is_locus(preferred):
        return preferred, True
    if not _port_open(preferred):
        return preferred, False
    for port in range(preferred + 1, preferred + 12):
        if not _port_open(port):
            return port, False
    raise RuntimeError(f"Ports {preferred}-{preferred + 11} are busy.")


def _port_open(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.3)
        return sock.connect_ex((HOST, port)) == 0


def _is_locus(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://{HOST}:{port}/api/state", timeout=0.6) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return "phase" in data and "version" in data
    except Exception:
        return False


def serve(demo: bool, port: int, open_browser: bool, window: bool = False) -> None:
    global APP
    chosen, already = find_port(port)
    url = f"http://{HOST}:{chosen}/"
    if already:
        log.info("Locus is already running at %s — reopening the map.", url)
        if window:
            open_ui(url, native=True)
        elif open_browser:
            webbrowser.open(url)
        return

    APP = LocusApp(demo=demo)
    httpd = ThreadingHTTPServer((HOST, chosen), Handler)
    Path(os.environ.get("LOCUS_PORT_FILE", Path.home() / ".locus-port")).write_text(str(chosen))
    log.info("Locus %s on %s%s", __version__, url, " (demo)" if demo else "")

    if window:
        thread = threading.Thread(target=httpd.serve_forever, name="locus-http", daemon=True)
        thread.start()
        try:
            open_ui(url, native=True)
        except KeyboardInterrupt:
            log.info("stopping")
        finally:
            httpd.shutdown()
            httpd.server_close()
            APP.device.stop()
        return

    if open_browser:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        log.info("stopping")
    finally:
        httpd.server_close()
        APP.device.stop()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Locus — Mac → iPhone USB location simulator")
    parser.add_argument("--demo", action="store_true", help="Run the map UI without a phone")
    parser.add_argument("--port", type=int, default=int(os.environ.get("LOCUS_PORT", DEFAULT_PORT)))
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--window", action="store_true", help="Open a native Locus window")
    parser.add_argument("--bind", default=HOST, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if args.bind not in {"127.0.0.1", "localhost"}:
        print("Locus only binds to 127.0.0.1.", file=sys.stderr)
        sys.exit(2)
    serve(
        demo=args.demo,
        port=args.port,
        open_browser=not args.no_browser and not args.window,
        window=args.window,
    )


if __name__ == "__main__":
    main()
