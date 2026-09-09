from __future__ import annotations

import asyncio
import inspect
import logging
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable

log = logging.getLogger("locus.device")

PHASES = ("no_phone", "tap_trust", "developer_mode", "setting_up", "ready")


async def _maybe(value: Any) -> Any:
    if inspect.isawaitable(value):
        return await value
    return value


def _exc_name(exc: BaseException) -> str:
    return type(exc).__name__


def _looks_like(exc: BaseException, *needles: str) -> bool:
    blob = f"{_exc_name(exc)} {exc}".lower()
    return any(n.lower() in blob for n in needles)


@dataclass
class DeviceState:
    phase: str = "no_phone"
    detail: str = "Plug in an iPhone with a data USB cable."
    demo: bool = False
    device_name: str | None = None
    udid: str | None = None
    ios: str | None = None
    simulated: bool = False
    lat: float | None = None
    lon: float | None = None
    label: str | None = None
    error: str | None = None
    can_enable_developer_mode: bool = False
    updated_at: float = field(default_factory=time.time)

    def as_dict(self) -> dict[str, Any]:
        return {
            "phase": self.phase,
            "detail": self.detail,
            "demo": self.demo,
            "device_name": self.device_name,
            "udid": self.udid,
            "ios": self.ios,
            "simulated": self.simulated,
            "lat": self.lat,
            "lon": self.lon,
            "label": self.label,
            "error": self.error,
            "can_enable_developer_mode": self.can_enable_developer_mode,
            "updated_at": self.updated_at,
        }


class DeviceManager:
    """Talks to a USB iPhone through Apple's developer Simulate Location channel."""

    def __init__(self, demo: bool = False) -> None:
        self.demo = demo
        self.state = DeviceState(demo=demo)
        if demo:
            self.state.phase = "ready"
            self.state.detail = "Demo mode — no phone required. Map clicks stay on this Mac."
            self.state.device_name = "Demo iPhone"
            self.state.ios = "demo"
        self._lock = threading.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._enable_devmode = threading.Event()
        self._stop = threading.Event()
        self._session: dict[str, Any] = {}
        self._last_setup_error = ""
        self._usb_seen = False

    def start(self) -> None:
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._run_loop, name="locus-device", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        loop = self._loop
        if loop is not None:
            try:
                loop.call_soon_threadsafe(loop.stop)
            except RuntimeError:
                pass
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
        if loop is not None and not loop.is_closed():
            loop.close()
        self._loop = None

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return self.state.as_dict()

    def request_developer_mode(self) -> dict[str, Any]:
        if self.demo:
            return self.snapshot()
        self._enable_devmode.set()
        self._update(phase="setting_up", detail="Enabling Developer Mode. Confirm on the iPhone if it asks.")
        return self.snapshot()

    def set_location(self, lat: float, lon: float, label: str | None = None) -> dict[str, Any]:
        return self._call(lambda: self._set_location(lat, lon, label))

    def clear_location(self) -> dict[str, Any]:
        return self._call(self._clear_location)

    def _call(self, coro_fn: Callable[[], Awaitable[Any]]) -> dict[str, Any]:
        if not self._loop:
            raise RuntimeError("device loop is not running")
        future = asyncio.run_coroutine_threadsafe(coro_fn(), self._loop)
        return future.result(timeout=45)

    def _run_loop(self) -> None:
        assert self._loop is not None
        asyncio.set_event_loop(self._loop)
        self._loop.create_task(self._supervise())
        self._loop.run_forever()

    async def _supervise(self) -> None:
        while not self._stop.is_set():
            try:
                if self.demo:
                    await asyncio.sleep(1.0)
                    continue
                await self._tick()
            except Exception as exc:
                log.exception("device tick failed")
                self._update(
                    phase="no_phone" if self.state.phase == "no_phone" else self.state.phase,
                    error=str(exc),
                    detail=self._friendly_error(exc),
                )
            await asyncio.sleep(1.6 if self.state.phase != "ready" else 4.0)

    def _update(self, **kwargs: Any) -> None:
        with self._lock:
            for key, value in kwargs.items():
                setattr(self.state, key, value)
            self.state.updated_at = time.time()
            self.state.demo = self.demo

    async def _tick(self) -> None:
        devices = await self._list_usb_devices()
        if not devices:
            await self._drop_session()
            self._update(
                phase="no_phone",
                detail="No iPhone on USB. Use a data cable, unlock the phone, and tap Trust.",
                device_name=None,
                udid=None,
                ios=None,
                can_enable_developer_mode=False,
                error=None,
            )
            return

        udid = devices[0]
        if self._enable_devmode.is_set():
            await self._enable_developer_mode(udid)
            self._enable_devmode.clear()

        ready = await self._ensure_ready(udid)
        if ready and self.state.phase != "ready":
            self._update(phase="ready", detail="Ready. Click the map, search, or drag the pin.", error=None)

    async def _list_usb_devices(self) -> list[str]:
        try:
            from pymobiledevice3.usbmux import list_devices
        except Exception as exc:
            self._last_setup_error = f"pymobiledevice3 import failed: {exc}"
            return []

        try:
            devices = await _maybe(list_devices())
        except Exception as exc:
            log.debug("list_devices: %s", exc)
            return []

        usb: list[str] = []
        other: list[str] = []
        for device in devices or []:
            serial = getattr(device, "serial", None) or getattr(device, "udid", None)
            if not serial:
                continue
            connection = str(getattr(device, "connection_type", "USB")).upper()
            if connection in {"USB", "1", "USBMUX"}:
                usb.append(str(serial))
            else:
                other.append(str(serial))
        self._usb_seen = bool(usb)
        return usb or other

    async def _create_lockdown(self, udid: str):
        from pymobiledevice3.lockdown import create_using_usbmux

        created = create_using_usbmux(serial=udid)
        lockdown = await _maybe(created)
        if hasattr(lockdown, "__aenter__"):
            entered = await lockdown.__aenter__()
            return (entered if entered is not None else lockdown), True
        if hasattr(lockdown, "__enter__"):
            return lockdown.__enter__(), False
        return lockdown, False

    async def _ensure_ready(self, udid: str) -> bool:
        try:
            lockdown, async_cm = await self._create_lockdown(udid)
        except Exception as exc:
            return self._handle_lockdown_error(exc)

        try:
            name = (
                getattr(lockdown, "display_name", None)
                or (getattr(lockdown, "all_values", {}) or {}).get("DeviceName")
                or "iPhone"
            )
            ios = str(getattr(lockdown, "product_version", None) or (getattr(lockdown, "all_values", {}) or {}).get("ProductVersion") or "")
            self._update(device_name=name, udid=udid, ios=ios or None)

            if self._is_locked(lockdown):
                self._update(
                    phase="tap_trust",
                    detail="Unlock the iPhone and keep it awake.",
                    can_enable_developer_mode=False,
                )
                return False

            if not await self._developer_mode_on(lockdown):
                self._update(
                    phase="developer_mode",
                    detail="Turn on Developer Mode: Settings → Privacy & Security → Developer Mode. Or click Enable Developer Mode.",
                    can_enable_developer_mode=True,
                )
                return False

            self._update(
                phase="setting_up",
                detail="Setting up developer image and location session…",
                can_enable_developer_mode=False,
                error=None,
            )
            await self._mount_ddi(lockdown)
            await self._open_location_session(lockdown, udid, ios)
            return True
        except Exception as exc:
            log.exception("setup failed")
            self._update(error=str(exc), detail=self._friendly_error(exc))
            if _looks_like(exc, "DeveloperMode", "developer mode"):
                self._update(phase="developer_mode", can_enable_developer_mode=True)
            elif _looks_like(exc, "Pair", "Trust", "PasswordRequired", "locked"):
                self._update(phase="tap_trust")
            else:
                self._update(phase="setting_up")
            return False
        finally:
            await self._close_lockdown(lockdown, async_cm)

    def _handle_lockdown_error(self, exc: BaseException) -> bool:
        if _looks_like(exc, "PairingDialog", "UserDenied", "pair", "trust"):
            self._update(
                phase="tap_trust",
                detail="Tap Trust on the iPhone. If nothing appears, unplug, unlock, and plug back in.",
                can_enable_developer_mode=False,
                error=str(exc),
            )
        elif _looks_like(exc, "PasswordRequired", "DeviceLocked", "locked"):
            self._update(
                phase="tap_trust",
                detail="Unlock the iPhone, then tap Trust if it asks.",
                error=str(exc),
            )
        elif _looks_like(exc, "NoDevice", "ConnectionFailed", "MuxException"):
            self._update(
                phase="no_phone",
                detail="USB saw the phone, then dropped. Try a data cable, another port, or unlock the phone.",
                error=str(exc),
            )
        else:
            self._update(phase="tap_trust", detail=self._friendly_error(exc), error=str(exc))
        return False

    def _is_locked(self, lockdown: Any) -> bool:
        # PasswordProtected means a passcode exists, not that the screen is locked.
        return False

    async def _developer_mode_on(self, lockdown: Any) -> bool:
        getter = getattr(lockdown, "get_developer_mode_status", None)
        if callable(getter):
            try:
                value = await _maybe(getter())
                if isinstance(value, bool):
                    return value
            except Exception:
                pass
        for attr in ("developer_mode_status", "developer_mode_enabled"):
            if hasattr(lockdown, attr):
                try:
                    value = getattr(lockdown, attr)
                    if inspect.isawaitable(value):
                        value = await value
                    if isinstance(value, bool):
                        return value
                except Exception:
                    pass
        values = getattr(lockdown, "all_values", {}) or {}
        status = values.get("DeveloperModeStatus")
        if isinstance(status, bool):
            return status
        if isinstance(status, dict):
            return bool(status.get("enabled") or status.get("status"))
        if isinstance(status, str):
            return status.lower() in {"true", "1", "enabled", "on", "yes"}
        if status is None:
            ios = str(getattr(lockdown, "product_version", "") or values.get("ProductVersion") or "16")
            try:
                major = int(ios.split(".")[0])
            except ValueError:
                major = 16
            if major < 16:
                return True
        return bool(status)

    def _use_writable_ddi_cache(self) -> None:
        cache = Path(__file__).resolve().parent.parent / "data" / "pymobiledevice3"
        cache.mkdir(parents=True, exist_ok=True)
        try:
            from pymobiledevice3 import common

            common._HOMEFOLDER = cache
        except Exception:
            pass

    async def _mount_ddi(self, lockdown: Any) -> None:
        self._use_writable_ddi_cache()
        try:
            from pymobiledevice3.services.mobile_image_mounter import MobileImageMounterService

            mounter = MobileImageMounterService(lockdown=lockdown)
            if hasattr(mounter, "copy_devices"):
                mounted = await _maybe(mounter.copy_devices())
                if mounted:
                    log.info("DDI already mounted: %s", mounted)
                    return
        except Exception as exc:
            log.info("could not query mounted images: %s", exc)
        try:
            from pymobiledevice3.services.mobile_image_mounter import auto_mount
        except Exception:
            try:
                from pymobiledevice3.services.mobile_image_mounter import MobileImageMounterService

                mounter = MobileImageMounterService(lockdown=lockdown)
                if hasattr(mounter, "mount_developer"):
                    await _maybe(mounter.mount_developer())
                return
            except Exception as exc:
                if _looks_like(exc, "AlreadyMounted", "already mounted"):
                    return
                raise

        try:
            await _maybe(auto_mount(lockdown))
        except Exception as exc:
            if _looks_like(exc, "AlreadyMounted", "already mounted"):
                return
            raise

    async def _open_location_session(self, lockdown: Any, udid: str, ios: str) -> None:
        if self._session.get("udid") == udid and self._session.get("loc") is not None:
            return

        await self._drop_session()
        closer: list[Any] = []
        errors: list[str] = []

        # iOS 17.4+ can do DVT over lockdown. Try that first so we don't hang on a tunnel.
        if self._ios_major(ios) >= 17:
            try:
                dvt, dvt_close = await asyncio.wait_for(self._open_dvt(lockdown), 12)
                loc, loc_close = await asyncio.wait_for(self._open_location(dvt), 12)
                closer.extend([dvt_close, loc_close])
                self._session = {"udid": udid, "loc": loc, "closers": closer, "provider": lockdown}
                return
            except Exception as exc:
                errors.append(f"lockdown DVT: {exc}")
                log.info("lockdown DVT failed: %s", exc)

            if not self._usb_seen:
                raise RuntimeError(
                    "iPhone is unlocked and paired over Wi-Fi, but this Mac does not see a USB data connection. "
                    "The cable is charge-only, loose, or on a charge-only port. "
                    "Unplug, use a cable that works in Finder / Photos, try another port, keep the phone unlocked, and tap Trust if it asks."
                )

            rsd, rsd_close = await self._open_rsd(udid)
            closer.append(rsd_close)
            dvt, dvt_close = await asyncio.wait_for(self._open_dvt(rsd), 15)
            loc, loc_close = await asyncio.wait_for(self._open_location(dvt), 12)
            closer.extend([dvt_close, loc_close])
            self._session = {"udid": udid, "loc": loc, "closers": closer, "provider": rsd}
            return

        dvt, dvt_close = await self._open_dvt(lockdown)
        loc, loc_close = await self._open_location(dvt)
        closer.extend([dvt_close, loc_close])
        self._session = {"udid": udid, "loc": loc, "closers": closer, "provider": lockdown}

    async def _open_rsd(self, udid: str) -> tuple[Any, Any]:
        errors: list[str] = []
        try:
            from pymobiledevice3.remote.rsd_tunnel import PreferredRsdTunnel

            tunnel = PreferredRsdTunnel(serial=udid)
            rsd = await asyncio.wait_for(tunnel.__aenter__(), 12)
            return rsd, lambda: tunnel.__aexit__(None, None, None)
        except Exception as exc:
            errors.append(f"PreferredRsdTunnel: {exc}")
            log.info("PreferredRsdTunnel unavailable: %s", exc)

        try:
            from pymobiledevice3.remote.userspace_tunnel import UserspaceRsdTunnel

            tunnel = UserspaceRsdTunnel(serial=udid)
            rsd = await asyncio.wait_for(tunnel.__aenter__(), 12)
            return rsd, lambda: tunnel.__aexit__(None, None, None)
        except Exception as exc:
            errors.append(f"UserspaceRsdTunnel: {exc}")
            log.info("UserspaceRsdTunnel unavailable: %s", exc)

        try:
            from pymobiledevice3.tunneld.api import get_tunneld_devices

            devices = await asyncio.wait_for(_maybe(get_tunneld_devices()), 5)
            for rsd in devices or []:
                if getattr(rsd, "udid", None) == udid or len(devices) == 1:
                    return rsd, lambda: _maybe(rsd.close())
        except Exception as exc:
            errors.append(f"tunneld: {exc}")

        raise RuntimeError(
            "Mac does not see a USB data connection, so the iOS 17+ developer tunnel cannot start. "
            "Use a data cable (not charge-only), try another port, unlock the phone, and tap Trust. "
            + " | ".join(errors[-3:])
        )

    async def _open_dvt(self, provider: Any) -> tuple[Any, Any]:
        from pymobiledevice3.services.dvt.instruments.dvt_provider import DvtProvider

        dvt_cm = DvtProvider(provider)
        if hasattr(dvt_cm, "__aenter__"):
            dvt = await dvt_cm.__aenter__()
            return (dvt if dvt is not None else dvt_cm), lambda: dvt_cm.__aexit__(None, None, None)
        return dvt_cm, lambda: None

    async def _open_location(self, dvt: Any) -> tuple[Any, Any]:
        from pymobiledevice3.services.dvt.instruments.location_simulation import LocationSimulation

        loc = LocationSimulation(dvt)
        if hasattr(loc, "__aenter__"):
            entered = await loc.__aenter__()
            return entered, lambda: loc.__aexit__(None, None, None)
        return loc, lambda: None

    async def _set_location(self, lat: float, lon: float, label: str | None) -> dict[str, Any]:
        if self.demo:
            self._update(simulated=True, lat=lat, lon=lon, label=label, detail=f"Demo pin → {lat:.5f}, {lon:.5f}")
            return self.snapshot()

        loc = self._session.get("loc")
        if loc is None:
            raise RuntimeError(self.state.detail or "iPhone is not Ready yet.")
        await self._invoke_set(loc, lat, lon)
        self._update(
            phase="ready",
            simulated=True,
            lat=lat,
            lon=lon,
            label=label,
            error=None,
            detail=f"Simulating {label or f'{lat:.5f}, {lon:.5f}'}",
        )
        return self.snapshot()

    async def _clear_location(self) -> dict[str, Any]:
        if self.demo:
            self._update(
                simulated=False,
                lat=None,
                lon=None,
                label=None,
                detail="Demo — on a real phone this restores GPS.",
            )
            return self.snapshot()

        loc = self._session.get("loc")
        if loc is None and self.state.udid:
            try:
                await self._ensure_ready(self.state.udid)
            except Exception as exc:
                log.info("rebuild session for clear: %s", exc)
            loc = self._session.get("loc")
        if loc is None:
            raise RuntimeError(
                "Phone must be plugged in to reset. Plug into USB-C, wait until Ready, then click Reset. "
                "If you already unplugged, restart the iPhone."
            )
        last_error = None
        for _ in range(2):
            try:
                await self._invoke_clear(loc)
                last_error = None
            except Exception as exc:
                last_error = exc
                log.info("clear attempt failed: %s", exc)
        if last_error:
            raise RuntimeError(
                "Reset did not reach the phone. Keep it unlocked on USB-C and try again, or restart the iPhone."
            ) from last_error
        self._update(
            phase="ready",
            simulated=False,
            lat=None,
            lon=None,
            label=None,
            error=None,
            detail="Reset sent. Open Maps — you should jump back to your real location.",
        )
        return self.snapshot()

    async def _invoke_set(self, loc: Any, lat: float, lon: float) -> None:
        for name in ("set", "simulate_location", "simulateLocation"):
            method = getattr(loc, name, None)
            if method:
                await _maybe(method(lat, lon))
                return
        raise RuntimeError("LocationSimulation has no set() method in this pymobiledevice3 version.")

    async def _invoke_clear(self, loc: Any) -> None:
        for name in ("clear", "stop", "stop_location_simulation"):
            method = getattr(loc, name, None)
            if method:
                await _maybe(method())
                return
        raise RuntimeError("LocationSimulation has no clear() method in this pymobiledevice3 version.")

    async def _enable_developer_mode(self, udid: str) -> None:
        self._update(phase="setting_up", detail="Asking the iPhone to enable Developer Mode. It may reboot.")
        lockdown, async_cm = await self._create_lockdown(udid)
        try:
            from pymobiledevice3.services.amfi import AmfiService

            amfi = AmfiService(lockdown)
            await _maybe(amfi.enable_developer_mode(enable_post_restart=True))
            self._update(detail="Developer Mode accepted. Waiting for the phone to come back…")
        except Exception as exc:
            if _looks_like(exc, "Passcode", "passcode"):
                self._update(
                    phase="developer_mode",
                    can_enable_developer_mode=True,
                    detail="This iPhone has a passcode. Enable Developer Mode yourself: Settings → Privacy & Security → Developer Mode. After the reboot, Locus will continue.",
                    error=str(exc),
                )
            else:
                self._update(
                    phase="developer_mode",
                    can_enable_developer_mode=True,
                    detail=self._friendly_error(exc),
                    error=str(exc),
                )
        finally:
            await self._close_lockdown(lockdown, async_cm)

    async def _drop_session(self) -> None:
        session, self._session = self._session, {}
        for closer in reversed(session.get("closers") or []):
            if closer is None:
                continue
            try:
                await _maybe(closer() if callable(closer) else closer)
            except Exception:
                log.debug("session close failed", exc_info=True)

    async def _close_lockdown(self, lockdown: Any, async_cm: bool) -> None:
        try:
            if async_cm and hasattr(lockdown, "__aexit__"):
                await lockdown.__aexit__(None, None, None)
            elif hasattr(lockdown, "__exit__"):
                lockdown.__exit__(None, None, None)
            elif hasattr(lockdown, "close"):
                await _maybe(lockdown.close())
        except Exception:
            pass

    def _ios_major(self, ios: str) -> int:
        try:
            return int(str(ios).split(".")[0])
        except (ValueError, AttributeError):
            return 16

    def _friendly_error(self, exc: BaseException) -> str:
        if _looks_like(exc, "DeveloperMode"):
            return "Developer Mode is off. Settings → Privacy & Security → Developer Mode, then reboot when iOS asks."
        if _looks_like(exc, "InvalidService", "DDI", "mounter", "image"):
            return "Developer Disk Image is not mounted yet. Keep the phone unlocked — Locus will retry."
        if _looks_like(exc, "tunnel", "RSD", "tunneld"):
            return "iOS 17+ needs a developer tunnel. Leave the cable in and keep the phone unlocked."
        if _looks_like(exc, "PasswordRequired", "locked"):
            return "Unlock the iPhone."
        if _looks_like(exc, "pair", "trust"):
            return "Tap Trust This Computer on the iPhone."
        return str(exc) or "Setup hit a snag. Unplug, unlock, tap Trust, plug back in."
