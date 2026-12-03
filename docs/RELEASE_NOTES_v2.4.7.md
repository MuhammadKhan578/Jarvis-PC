# Jarvis PC v2.4.7 release notes

This is a PC-only release. It builds on the tested v2.4.6 baseline and keeps the
existing modules and behaviour intact. Mobile v2.3.5 is **not** part of this
release and is not claimed as finished.

## New in v2.4.7

### Deterministic PC power control

- Bare `shutdown` / `shut down` now means **PC shutdown**, not closing Jarvis.
  `exit jarvis`, `quit jarvis` and `shutdown jarvis` still close only Jarvis.
- A power action needs two local turns: a request, then an explicit
  `confirm shutdown` / `confirm restart` / `confirm sleep`.
- The model and remote callers cannot mint that confirmation.
- Uses `shutdown.exe /s /t 0` and `/r /t 0`; `/f` is never used by default.
- A failure is reported with the real Windows exit code, never as success.
- `Ctrl+Alt+S` clears any pending power confirmation.
- Phone, Asterisk and Device Link cannot request, confirm or cancel PC power.
- See `docs/POWER_CONTROL.md`.

### Natural language and corrections

- New shared clean-up for speech transcripts: hesitations, politeness,
  repeated command words, common misheard wake words and a few Roman-Urdu
  spellings.
- Corrections replace the previous command: `no, open chrome` becomes
  `open chrome`.
- Bare answers such as `yes`, `no`, `ok`, `acha`, `stop` and `cancel` are kept.
- Pure noise is dropped instead of being sent as a command.
- English, Roman Urdu, Urdu script and mixed-language cases are covered by
  tests. Gemini remains the reasoning/planning model.

### Honest voice and microphone reporting

- New audio capability report: input type, echo risk, installed AEC/noise
  backends, and whether real-time music/vocal separation exists.
- Virtual/loopback inputs are warned about and labelled
  `[VIRTUAL - NOT TRUSTED]` in the microphone picker.
- An idle active session returns to standby after 3 minutes.
- The release still does **not** claim acoustic echo cancellation, noise
  suppression, music/singer separation, a local wake-word detector or voice
  barge-in. See `docs/VOICE_LIMITS.md`.

### Simulation-first robotics

- New adapter interface, deterministic simulator, workspace/speed/step guard,
  local two-turn move confirmation, guest/user/admin permission levels and a
  software emergency stop.
- The model-facing tool can report, request and stop, but cannot confirm its own
  move or change permissions.
- Every simulated move says **SIMULATION ONLY**. No physical robot driver ships.
- See `docs/ROBOTICS.md`.

### Real PC sensors

- CPU, memory, disk, uptime, network, battery, temperature and fan readings from
  `psutil`.
- Missing sensors are returned as `available: false` with a note. Values are
  never invented.
- See `docs/SENSORS.md`.

### Device Link throttling

- Repeated wrong pairing codes or wrong tokens from one client now trigger a
  temporary per-client block.
- Device Link transport is still plain HTTP on the LAN, not encrypted. Do not
  expose port 8766 to the internet. See `docs/PC_LINK.md`.

## Verification

- `compileall`: clean.
- Full unit suite: **197/197 pass**.
- `pip check`: clean.
- No existing test was disabled.
- Automated power tests use a fake runner; no real shutdown or restart is
  performed.

## Honest limits

- No live microphone, music-through-speakers or real-device QA was performed in
  this release round.
- Gemini neural TTS was blocked by a `429` quota during development.
- Device Link is not encrypted.
- The robotics layer is a simulator; no real robot or robot sensor bus ships.
- The HUD remains the existing 2-D Tkinter arc reactor.
- Mobile v2.3.5 remains pending real-device QA and is not included here.
