# Locus

A Mac app that spoofs an iPhone’s location over **USB**, using Apple’s official developer **Simulate Location** channel — the same one as Xcode → Debug → Simulate Location.

Click the map. Search a city or stadium. Drag the pin. Walk with the joystick. Play a GPX file. Hit **Reset to real GPS** before you unplug.

This is not a jailbreak. It does not hide simulated location from apps. Apple marks the location as simulated, and many apps can see that.

## What you need

- A Mac (macOS 13+)
- Python 3.10 or newer (first launch creates a local `.venv`)
- An iPhone on a **data** USB-C / Lightning cable, plugged **straight into the Mac** (not a charge-only cable, not a dongle)
- Unlock the phone and tap **Trust**
- iOS 16+: **Settings → Privacy & Security → Developer Mode** on

## Run

```bash
git clone https://github.com/arya51-ai/locus.git
cd locus
./run.sh            # real iPhone
./run.sh --demo     # map only, no phone
./run.sh --window   # native Locus window
```

Or double-click `Start.command`, or open `macos/Locus.app`. To pin a Dock copy that keeps working after you move the repo:

```bash
./macos/install-dock.sh
```

The first launch creates `.venv` and installs `pymobiledevice3` + `pywebview`. The UI binds to `127.0.0.1` only. A second launch reopens the map.

## How to use it

1. Plug the iPhone into a Mac USB-C port with a data cable.
2. Unlock it. Tap **Trust This Computer**.
3. Wait until the side panel says **Ready**.
4. Click the map, search, drag the pin, or use the joystick.
5. Click **Reset to real GPS**. Then unplug.

Already unplugged with a fake pin still showing? Plug back in, wait for Ready, click Reset. If that still fails, **restart the iPhone**.

## What this is / is not

| It is | It is not |
| --- | --- |
| The same Simulate Location API Xcode uses | A jailbreak |
| Detectable by apps and by iOS | An anti-detect / stealth spoof |
| USB developer tooling for a phone you own | A remote / Wi-Fi spoof (Wi-Fi pairing is not enough on iOS 17+) |

If an app rejects simulated locations, Locus cannot work around that. Do not ask the project for jailbreak or anti-detect help.

## Reset

Reset talks to the phone over the same developer session that set the pin. Keep the cable in. The in-app button is the real control — unplugging does not always restore GPS by itself.

## Tests

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m unittest discover -s tests -v
```

## License

MIT. Built on [pymobiledevice3](https://github.com/doronz88/pymobiledevice3).
