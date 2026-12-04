# Jarvis PC Audit (v2.4.8 working tree)

**Date:** 2026-12-04 (local)  
**Repo:** `C:\Users\Shahid\Desktop\Jarvis Github for PC` (commit base `4dfdcd0` at time of work)  
**Test snapshot before these changes:** 237 passed (after Issues 01–03 + permissions). After adding Device Link TLS, sensor hub, health, 3D HUD and related tests: **259 passed**, `compileall` clean.

This audit follows the rule: **inspect first, smallest changes, preserve behavior, add regression tests, never delete features/configs/HUD/memory/phone/Asterisk/Twilio/smart-home/security, never fake success.**

---

## Executive summary (what was verified)

| Area | Result |
|------|--------|
| Baseline (earlier phase) | `compileall` exit 0, full suite **197/197 OK**, `pip check` clean at v2.4.7 baseline (`c072703`) — historical record. |
| Issues 01–03 (reproduced + fixed in commit `4dfdcd0`) | Power normalization/wake word/voice ordering regressions addressed with tests. |
| This pass (new work) | Device Link: optional **TLS** (self-signed, localhost/127.0.0.1/LAN private binds only), public bind refused, plain HTTP warning retained for current phone compatibility. **Central critical registry** extended conceptually; remote auth flows preserved for messaging/calls (power/robot always local-only). **External sensor hub** (`sensor_hub`) for ESP32/serial/MQTT/Home Assistant with honest “unavailable/disconnected” or explicit `SIMULATED` label. **Health snapshot** (`health_operation`) local-only, no Gemini/network by default. **Optional 3D HUD** (`hud3d`, localhost 127.0.0.1) with WebGL fallback to 2D; Tkinter HUD unchanged. |

---

## Evidence: Issues 01–03 (from prior session, kept)

### Issue 01 — Power fast path missed natural phrasings
- **Repro (documented):** e.g. `"PC shutdown karo immediately"`, `"mera computer abhi band kar do"` normalized in a way that prevented `_detect_action`/matcher from returning `shutdown` before fix.
- **Root causes:** `_norm` did not strip trailing adverbs/possessive/leading wake fragments in the old form; `_detect_action` behavior was too strict around “jarvis”.
- **Fix:** `jarvis_core/power.py` normalization strips qualifiers/adverbs; quick-shutdown flow added with explicit local gating and confidence/owner/auth context attached from `jarvis.py` queue hop. Tests added in `tests/test_power_safety.py`.

### Issue 02 — “Travis” → “Jarvis” corruption
- **Repro:** strings like “Travis Scott”, “play Travis Scott” could be misclassified/fixed toward Jarvis in old behavior.
- **Fix:** wake handling moved to shared `jarvis_core/nlu.py`; “Travis” treated as name unless prefixed (`hey/hi/ok/okay` + `travis`). “travis” removed from Roman fixes. Tests in `tests/test_wake_word.py`.

### Issue 03 — Speaker verification after cloud STT
- **Repro:** `mic_listener` flow could call `recognize_google` before voice verification.
- **Fix:** verify on raw audio before cloud request; rejected audio never uploaded. Provenance (confidence/owner/auth) passed to power quick-shutdown context. Tests in `tests/test_voice_privacy.py`.

---

## This pass: changes made (high level)

### Device Link (`jarvis_core/device_link.py`)
- Added **transport security options**: `device_link_tls` config, TLS certificate generation via `cryptography` (self-signed, SANs for localhost/127.0.0.1 and LAN IP), HTTPS wrapper for the listener.
- **Host validation** refuses public bind addresses (must be loopback/private/LAN). Returns honest errors.
- `status_info()` reports `tls`, `scheme`, and a **warning** if running plain HTTP (keeps current phone flow possible but explicit).
- `device_link_operation` adds `tls on/off`, `tls_status`-style actions (`cert`). `start_server(host, port, tls=None)`.
- **Not changed:** pairing, token auth, rate limiting, upload staging, save confirmation flow, `/link/*` endpoints logic beyond adding TLS wrapping.

### Critical actions / permissions
- `jarvis_core/permissions.py` + `core.guard` integration remains the single hook. Remote confirmation is **still blocked for power/robot**; **messaging/call confirmations** retain existing remote-allowed behavior where previously permitted (tested). Quick shutdown is an explicit opt-in with local-only enforcement and fallbacks (see `power.py`).

### External sensors (`jarvis_core/sensor_hub.py`, new)
- Adapters: **Serial/ESP32 JSON lines**, **MQTT** (paho optional), **Home Assistant REST** (stdlib `urllib`).  
- Rules: **no invented numbers**. Missing libs/ports/broker/token/entity → `available=false` with reason.  
- **`simulated: true` in config only** → readings marked **SIMULATED** in notes/source.  
- Wired into tools (`sensor_hub_operation`), diagnostics, health snapshot. `tests/test_sensor_hub.py` covers honesty paths (no network required).

### Health (`jarvis_core/health.py`, new) + diagnostics updates
- `health_operation` runs a **fast local snapshot** (no Gemini/network): core packages, CPU/mem/disk, PC sensors, external sensors, audio trust, voice lock state, quick shutdown, critical approval mode, Device Link (warns if running plain HTTP), robotics label, scheduler count.
- `diagnostics.py` includes additional checks (voice lock, external sensors summary, critical approval, quick shutdown, Device Link transport) with adjusted “critical failures” exclusions as appropriate.
- Tests: `tests/test_health.py`.

### 3D HUD (`jarvis_core/hud3d.py`, new)
- Local HTTP server on **127.0.0.1:8767** serves a page that loads Three.js from CDN when available, shows **state/mission/sensor snapshots** from `/state.json`, and **falls back to 2D** if WebGL/CDN unavailable (honest label).  
- **Tkinter HUD (`jarvis_core/hud.py`) unchanged**; `hud3d_operation` exposed as a tool.

### Config (`core.CONFIG_DEFAULTS`)
- Added opt-in defaults (honest, default off unless noted): `quick_shutdown` (False), `critical_approval` (False), `device_link_tls` (False), `hud3d` (True), `external_sensors` ([]).

---

## Known limitations / not tested (honest)

- **Real microphone enrollment + speaker verification quality:** depends on hardware; not verified in automated tests.
- **Voice while music plays / singer separation / AEC / barge-in:** **not implemented**; reports must stay honest (audio_frontend/limits docs). No claims of perfect separation.
- **Device Link TLS end-to-end with real Android app:** automated tests mock TLS wrapping/start paths; **real phone pairing over HTTPS not verified** on device in this pass.
- **3D HUD real browser/WebGL visual QA:** server and fallback logic exist; **visual verification not done** here.
- **External hardware (ESP32/serial/MQTT/HA):** adapters implemented with error handling; **no physical device tests** performed.
- **Robotics:** remains **simulation-first**; no physical hardware integration added.
- **Mobile (Android):** not touched in this pass; prior note remains (device disconnected in earlier work).

---

## Recommended next steps (safe order)

1. On a real LAN, run `device link start` with TLS on, connect phone, verify upload/save flow; document cert install steps for the phone app.
2. Add a small `docs/HUD3D.md` note (optional) and wire a voice phrase if desired (not done to avoid behavior surprises).
3. If you want, I can also draft `docs/RELEASE_NOTES_v2.4.8.md` and update `docs/FEATURE_MATRIX.md` / `docs/PC_LINK.md` / `docs/TROUBLESHOOTING.md` in the same pass.
