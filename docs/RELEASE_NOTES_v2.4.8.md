# Jarvis PC v2.4.8 release notes

This is a PC-only release on top of the v2.4.7 baseline. It preserves existing
modules and behavior (HUD/Tkinter, memory, phone/Asterisk/Twilio, smart home,
Device Link pairing/upload/save flow, robotics simulation safety). Mobile v2.3.5
is **not** part of this release and is not claimed as finished.

## New in v2.4.8

### Power and critical-action safety

- **Quick Shutdown Mode** (explicit opt-in, default off): `quick shutdown on/off/status`.
  When enabled, a clear local shutdown command can execute in one turn only if the
  command is local, owner voice is verified (when voice lock is enabled), session is
  authenticated, and confidence is high (>=0.90). Any doubt falls back to the existing
  two-turn `confirm shutdown`. Uses `shutdown.exe /s /t 0`; never `/f`.
- **Central critical-action registry** (`permissions.py`): classifies power, file delete,
  message send, purchase, admin change, robot move. `core.guard()` consults it.
  Remote callers cannot confirm local-only power/robot actions. Strict mode supports
  one-time local approval codes (`approve <code>`). Existing remote-authenticated
  phone/message confirmation behavior is preserved where applicable.

### Voice/language fixes (from audit issues)

- **Issue 01:** Natural shutdown phrasings now normalize trailing adverbs and leading
  possessives/wake words (`PC shutdown karo immediately`, `mera computer abhi band kar do`,
  `Jarvis, PC shutdown karo...`), while `shutdown jarvis` remains process exit.
- **Issue 02:** `Travis` is no longer treated as Jarvis wake word on its own and is not
  rewritten to `jarvis`; only `hey/hi/ok/okay travis` is accepted as misheard wake.
- **Issue 03:** Speaker verification runs on raw local audio **before** cloud STT;
  rejected speaker audio is never uploaded. Utterance provenance is attached for
  quick-shutdown safety checks.

### Device Link transport security (optional)

- Optional **TLS/HTTPS** with local self-signed certificate (`device link tls on/off`),
  generated locally via `cryptography`; key/cert stored in gitignored data dir.
- **Public bind addresses refused**; Device Link remains LAN/loopback/private only.
- Plain HTTP still supported for current phone build compatibility, with honest warning.
  **Never expose port 8766 to the internet.**

### External sensors (honest, extensible)

- New `sensor_hub` for ESP32/serial JSON lines, MQTT, and Home Assistant REST.
- Missing port/library/broker/token/entity returns unavailable/disconnected — **no invented values**.
- Explicitly configured `simulated: true` adapters are labeled **SIMULATED**.

### Health diagnostics

- New local `health_operation` snapshot (no Gemini/network): reports OK/WARN/FAIL with
  real values/sources for core packages, system, PC sensors, external sensors, audio trust,
  voice lock, quick shutdown, critical approval, Device Link, robotics, scheduler.

### 3D HUD (optional)

- New localhost-only 3D HUD (`hud3d`, `127.0.0.1:8767`) using WebGL/Three.js when available;
  falls back to 2D canvas if unavailable. No cloud telemetry. Existing Tkinter HUD remains.

## Verification

- `python -m compileall -q jarvis_core tests`: clean
- Full unit suite: **259/259 pass** (no tests disabled)
- No real shutdown/restart performed by automated tests

## Honest limits / not tested

- No real microphone/music/singer/AEC/barge-in QA in this pass; no music separation claimed.
- No real Device Link HTTPS phone pairing tested on device; TLS path tested by unit/mocked checks.
- No real 3D HUD browser/WebGL visual QA beyond local smoke.
- No physical ESP32/serial/MQTT/Home Assistant hardware test.
- Robotics remains simulation-first; no real robot driver/sensors/SLAM/certified e-stop.
- Mobile v2.3.5 pending real-device QA; not included.