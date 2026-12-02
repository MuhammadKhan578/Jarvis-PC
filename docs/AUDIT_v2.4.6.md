# Jarvis PC v2.4.6 — technical audit for Level 3 + Level 4 upgrade

Status: read-only audit. No runtime source was changed for this report.

Baseline:

- Commit: `30910749f7c7c781b64d109f7a7fa1bfbad7a116` (`v2.4.6`)
- Branch: `main`
- Working tree: clean
- Python: 3.12.0
- `compileall`: clean
- Existing tests: `90/90` passed
- `pip check`: no broken requirements

The upgrade must be additive and modular. Existing working modules stay in
place; only the broken shutdown routing and the bypassable critical-action
guard need behavioural correction.

---

## 1. Executive findings

### P0 — fix before calling the upgrade safe

1. **Spoken/typed `shutdown` exits Jarvis instead of shutting down Windows.**
   `_is_exit_command()` at `jarvis.py:5911-5916` matches bare `shutdown` and
   `shut down`; `handle_command()` then calls `sys.exit(0)` at
   `jarvis.py:5933-5936`. The real Windows power tool is never reached.
2. **The real power tool always waits 30 seconds.**
   `power_action()` at `jarvis.py:3032-3040` uses
   `shutdown /r /t 30` and `shutdown /s /t 30`. The 30 seconds is Windows'
   timer, not a UI message. `jarvis_core/computer.py:1194` also announces the
   delay.
3. **Confirmation is a model-supplied boolean, not user authentication.**
   `core.guard()` at `jarvis_core/core.py:557-566` trusts `confirmed=true`,
   and it returns `None` entirely when safe mode is off (`:559-560`).
   `system_operation()` at `jarvis_core/computer.py:1193-1202` then calls
   `power_action(..., confirmed=True)`, so the second gate is always open.
4. **Device Link is plain HTTP on the LAN.**
   `jarvis_core/device_link.py:3-31` uses `ThreadingHTTPServer` on
   `0.0.0.0:8766`; tokens are DPAPI-protected at rest, but transport is not
   encrypted. This is not acceptable for remote power or file control on an
   untrusted network.
5. **True voice barge-in is not implemented.**
   `_capture_phrase()` at `jarvis.py:5584-5596` throws away all microphone
   audio while `speaking` is set. The current "stop" path is the
   `Ctrl+Alt+S` hotkey (`jarvis.py:5280-5282`) and mouse-corner emergency stop,
   not interrupting Jarvis by voice.

### P1 — required Level 3/4 gaps

- No robotics module, adapter interface, simulator, or physical-motion safety
  layer. There is no real sensor subsystem; only PC telemetry and screenshots.
- The HUD is a 2-D Tkinter arc-reactor overlay (`jarvis_core/hud.py:1-3`,
  `:54-75`), not an interactive 3-D HUD.
- Audio front-end is RMS/VAD-style gating with microphone boost
  (`jarvis.py:5506-5568`), not acoustic echo cancellation, noise suppression,
  or music/speech separation.
- Natural-language handling has useful filler/STT repair tables
  (`jarvis.py:3108-3142`, `:3506-3515`, `:5677-5704`) but no explicit
  correction/incomplete-sentence/ambiguity state machine.
- Diagnostics count devices (`jarvis_core/diagnostics.py:60-86`,
  `:179-181`); they do not test real microphone intelligibility, speaker echo,
  Gemini latency, or power-control safety.
- Sensitive-action coverage is per-call-site and can be bypassed by
  PowerShell aliases, terminal typing, or safe mode being disabled.

---

## 2. Shutdown and power control — exact trace

### Current spoken path

`jarvis_app.py:600-606` → HUD command queue → `jarvis.py:6170-6191` →
`handle_command()` → `_is_exit_command()` → `sys.exit(0)`.

`_is_exit_command()` matches:

- exact `shutdown`
- exact `shut down`
- `exit jarvis`
- `terminate system`
- `shutdown jarvis`
- `jarvis shutdown`
- `shut down jarvis`

Consequences:

- `shutdown` / `shut down` closes only the Jarvis process.
- `shutdown pc` / `pc shutdown karo` do not match the exit path and go to
  Gemini, which may call `power_action`.
- Bare `sleep` goes to Gemini; `go to sleep` / `standby` only put Jarvis in
  standby (`jarvis.py:5919-5921`, `:5938-5942`).

### Current OS power paths

| Path | Code | Command | Guard |
|---|---|---|---|
| Direct Gemini tool | `jarvis.py:3032-3040` | lock: `rundll32.exe user32.dll,LockWorkStation`; sleep: `rundll32.exe powrprof.dll,SetSuspendState 0,1,0`; restart: `shutdown /r /t 30`; shutdown: `shutdown /s /t 30`; cancel: `shutdown /a` | `_legacy_guard` only for sleep/restart/shutdown; lock/cancel unguarded |
| `system_operation("power")` | `jarvis_core/computer.py:1189-1205` | forwards to `power_action` after guard | calls `power_action(..., confirmed=True)`, so the second guard is green |
| PowerShell | `jarvis.py:2253-2278` | any model-written command | only if `core.powershell_is_dangerous()` matches; `_DANGEROUS_PS` misses PowerShell cmdlets and `shutdown -s` hyphen form |
| Terminal typing | `jarvis.py:2019-2028`, `:2148-2164` | open `cmd`, type `shutdown /s /t 0`, press Enter | `type_text` has no guard; normal Enter has no guard |
| HUD quit | `jarvis_app.py:1068-1072` | `os._exit(0)` | process exit only |

No `/f` is used in the current shutdown/restart commands. That part is already
correct. The only nearby `/f` is an unrelated blocked file-delete string at
`jarvis.py:2243`.

Cancellation exists only as `power_action("cancel")` → `shutdown /a` at
`jarvis.py:3040`. It is not connected to `Ctrl+Alt+S`, and there is no pending
power state or countdown UI.

### Required correction

- Bare `shutdown` and `shut down` must mean **PC shutdown**, not Jarvis exit.
- `exit jarvis`, `quit jarvis`, `terminate jarvis`, and `shutdown jarvis` may
  remain process-exit commands.
- A local fast path must own power parsing and never wait for Gemini.
- First request must create a short-lived pending record and ask for an
  explicit confirmation phrase. A second explicit turn executes.
- Execution must use:
  - shutdown: `shutdown.exe /s /t 0`
  - restart: `shutdown.exe /r /t 0`
  - cancel: `shutdown.exe /a`
- No `/f` by default. A force path, if ever added, must be a separate,
  explicitly privileged option and must not be the default.
- Return success only when the process return code is 0 and the expected
  Windows command was actually issued. Never say "shutting down" if the
  command failed.
- Audit both blocked and successful power requests.
- A local trusted gesture, local Windows session, or configured PIN/Windows
  Hello check must authorise execution. Raw voice alone is not authentication.
- Remote Device Link callers must not be able to issue power commands without a
  local approval step and encrypted transport.

---

## 3. Sensitive-action and confirmation audit

`core.guard()` currently returns a confirmation string only when safe mode is
on and `confirmed` is false. This is a useful UX gate, but it is not an
authentication boundary.

Existing guarded areas include:

- file move/rename/delete/organise: `jarvis_core/computer.py:579-618`
- UI close/press: `jarvis_core/computer.py:264-275`
- screen click: `jarvis.py:2376-2385`
- file overwrite: `jarvis.py:2323-2333`
- scheduler risky add/remove/clear: `jarvis_core/agent.py:749-752`, `:777`,
  `:796`
- legacy tools: `jarvis.py:1876-1885` and call sites
- power: `jarvis.py:3044-3049`, `jarvis_core/computer.py:1193-1198`

Required additions:

1. Separate **critical actions** from ordinary guarded actions. Critical
   actions must require an explicit user confirmation *and* a local trusted
   gesture/session check even when safe mode is off.
2. Critical set must include: PC shutdown/restart/hibernate, forced process
   termination, deletion/overwrite outside a user-approved folder, sending
   messages/email, purchases/payments, account/security changes, admin/UAC
   operations, remote file writes, and any robot motion.
3. Add a pending-confirmation nonce. The model may request an action, but it
   may not mint the confirmation itself.
4. Audit successful actions as well as blocked ones.
5. Extend dangerous-command detection for:
   - `Stop-Computer`, `Restart-Computer`
   - `shutdown -s`, `shutdown -r`, `shutdown /s`, `shutdown /r`
   - `rundll32 ... ExitWindowsEx`
   - terminal-bound `type_text(...)` followed by Enter when the text contains
     a power/delete/security command
6. Make safe mode's off state affect only low-risk convenience guards. It must
   not disable critical-action confirmation.

---

## 4. Voice and audio audit

### What exists

- Wake-word matching with many misheard variants:
  `jarvis.py:5323-5344`.
- Active-session conversation without repeating the wake word:
  `jarvis.py:5846-5849`.
- Push-to-talk fallback: `Ctrl+Alt+J` at `jarvis.py:5301-5308`.
- Mic mute, device picker, live level, and warning states:
  `jarvis_app.py:487-527`, `:640-642`, `:671-731`.
- Stop-everything hotkey: `Ctrl+Alt+S` at `jarvis.py:5280-5282`, `:5309`.
- Optional MFCC speaker lock: `jarvis_core/voice_id.py:1-6`, `:177-185`,
  threshold `0.80`.
- Adaptive noise floor and speech trigger:
  `jarvis.py:5539-5568`.
- TTS fallback chain: Edge TTS → Google fallback → Windows SAPI:
  `jarvis.py:1039-1145`.

### Important implementation facts

- The wake word is **post-STT**, not a local keyword spotter. While
  “asleep,” `_capture_phrase()` still records every energy-detected phrase and
  `_recognize_speech()` sends it to Google before `_find_wake()` runs
  (`jarvis.py:5784-5849`). Room speech, TV and lyrics can be uploaded even
  when Jarvis is asleep.
- The wake word can occur anywhere in the sentence, and fuzzy matching accepts
  many similar words (`jarvis.py:5327-5337`). This improves recall but increases
  false wakes.
- After a Jarvis question, any recognised text within 90 seconds is accepted
  without a wake word (`jarvis.py:4068-4073`, `:5841-5842`). Background TV can
  become a command.
- `is_awake` has no inactivity timeout. It is cleared only by an explicit sleep
  command, HUD toggle, or exit (`jarvis.py:5938-5942`,
  `jarvis_app.py:608-619`). Once awake, any recognised phrase is queued.
- There are two unrelated “voice locks”: `VOICE_LOCK` locks the TTS gender to
  male (`jarvis.py:97`, `:5431-5444`), while `voice_id.enabled` is the optional
  speaker check (`jarvis_core/voice_id.py:101-106`). They must not be confused.
- Enrollment uses `sr.Microphone()` with no device index (`jarvis.py:134`),
  not `_resolve_mic()`. Enrollment can therefore use a different microphone
  from the command path.
- The speaker gate runs only on the PC mic path. Typed input, hotkeys, phone,
  Asterisk and Device Link bypass it (`jarvis.py:5873-5883`,
  `jarvis_core/phone_line.py:270-300`,
  `jarvis_core/asterisk_line.py:621`).
- Speech recognition uses `recognize_google(..., language="en-IN")` and gets
  only text: no confidence, no N-best, no language probability
  (`jarvis.py:5727-5738`). Any non-empty text is accepted after the optional
  speaker gate.
- The voiceprint itself is not uploaded, but the speech clip **is** sent to
  Google's free Web Speech endpoint. The release note's “no audio is uploaded”
  claim applies only to the stored speaker vector.
- `MIC_NOISE_MULT = 3.0` is defined but unused; the real trigger uses hard-coded
  `1.8` and `0.6` multipliers (`jarvis.py:162`, `:5564-5568`).
- `RELAY_MONITOR = True` also plays relayed TTS locally
  (`jarvis.py:493-494`, `:1721-1742`), creating another echo path.
- Dictation opens its own microphone stream and does not check `speaking` or
  the speaker lock (`jarvis_core/dictation.py:220-282`). It can transcribe
  music or Jarvis's own TTS into the focused app.
- `mic_test()` selects the loudest microphone (`jarvis.py:5361-5388`), so a
  speaker-coupled mic can win while music is playing.

### What does not exist

- Acoustic echo cancellation.
- Noise suppression beyond level gating and gain.
- Music/speech source separation.
- Real speaker diarisation or robust "user vs singer/TV" classification.
- Voice barge-in while Jarvis is speaking.
- Hardware capability detection for AEC/array microphones.
- Confidence-based command execution.
- Local wake-word detection.
- Conversation timeout / turn-taking model.

### Current hardware reality on this PC

- CPU: Intel Core i5-6400, 4 cores / 4 threads
- RAM: 7.9 GB
- GPU: Intel HD Graphics 530
- Audio devices include Realtek HD Audio, Intel Display Audio, FxSound,
  Voicemeeter, VB-CABLE, and WO Mic
- Windows default input is currently a virtual `CABLE Output`
- Several WO Mic / VB-CABLE endpoints are in an error state
- The `_auto_pick_mic()` logic probes for only 0.6 s and can fall back to the
  Windows default if the user is silent during the scan
  (`jarvis.py:336-347`, `:5754-5774`)

This means music-through-speakers separation cannot be guaranteed on the
current hardware/software stack. The honest implementation is:

1. Prefer a headset or USB microphone array. This is the only reliable fix for
   echo and background music.
2. Add optional WebRTC AEC + RNNoise/noise-suppression stages behind feature
   flags. If the dependencies or device do not support them, disable the
   feature and say so.
3. Detect whether the selected input is virtual/loopback and refuse to treat it
   as a trusted command microphone for sensitive actions.
4. Use VAD plus speaker verification plus confidence. Low confidence must ask
   for clarification or reject the command; it must not execute.
5. Keep a visible "music mode" diagnostic showing what the microphone is
   hearing and why a phrase was accepted or rejected.
6. Never claim "separates singer from user" unless a real test recording
   proves it on this machine.

### Barge-in design

The microphone stream must stay open while TTS plays, but the current code
discards it (`jarvis.py:5587-5596`). Add a barge-in detector that:

- listens for a short interrupt vocabulary (`stop`, `ruko`, `chup`, `cancel`,
  `Hey Jarvis stop`) or a strong VAD onset;
- sets `stop_flag` and stops pygame playback immediately;
- clears the TTS queue;
- waits for the echo tail to decay (or uses AEC) before recognising the next
  command;
- does not execute a command from speaker echo.

Without AEC/headset, this will be unreliable and must be labelled as such.

---

## 5. Natural-language and routing audit

### Existing strengths

- Local greeting/small-talk path: `jarvis.py:3148-3206`.
- Filler removal for app/site commands: `jarvis.py:3506-3515`.
- Multi-step parsing for "open X and Y": `jarvis.py:3506-3598`.
- STT repair table and context corrections: `jarvis.py:5677-5704`.
- Local fast paths for time, CPU/RAM/battery, screenshots, apps, YouTube,
  Google, volume, media: `jarvis.py:3831-3943`.
- Hook fast paths for email, resume, voice, Asterisk, Device Link:
  `jarvis_core/__init__.py:760-844`.

### Gaps

- Filler lists are command-specific, not a shared normalisation layer.
- No explicit correction state: "no, I meant ..." is not modelled.
- Incomplete sentences rely on Gemini context; there is no local ambiguity
  score with a targeted clarification.
- Urdu script, Roman Urdu, English, and mixed input are not tested as one
  matrix.
- Local fast-path intent detection is regex/word-set based. It can miss
  natural phrasing and can over-match short phrases.
- Raw `SYSTEM_PROMPT` still says "Execute immediately and never ask for
  confirmation" at `jarvis.py:4944-4947`; `jarvis_core.install` patches it at
  runtime (`jarvis_core/__init__.py:642-653`), but the source is contradictory
  and easy to regress.

### Required design

Add `jarvis_core/nlu.py` (or an equivalent module) with:

- one normaliser for punctuation, repeated words, fillers, Roman-Urdu
  spelling variants, and common STT confusions;
- a correction marker (`no`, `nahi`, `matlab`, `I mean`, `sorry`) that
  replaces the previous pending intent instead of appending a new command;
- a confidence/ambiguity result: `clear`, `needs_clarification`,
  `unsafe_guess`;
- local intent matches that return a structured command, not spoken text;
- a strict boundary: anything not confidently local goes to Gemini unchanged.

Keep Gemini as the reasoning/planning/tool-choice engine. Do not move
open-ended reasoning into regexes, and do not let local parsing invent model
IDs or tool names.

---

## 6. Level 3 / Level 4 capability matrix

| Capability | Current state | Honest level | Required upgrade |
|---|---|---|---|
| Automation missions | Persistent mission plans, step execution, reports, cancel/defer (`jarvis_core/agent.py:83-409`) | Level 3 partial | Add explicit permission levels, step-level approval for critical tools, resumable checkpoints, better failure reporting |
| Visual intelligence | Screenshots, live screen frames, Gemini vision, visual guide (`jarvis.py:1516-1667`; `jarvis_core/showcase.py`) | Level 3 partial | Add local OCR/grounding where practical, visual change detection, no fake object tracking |
| Smart home | `jarvis_core/smarthome.py`, Home Assistant integration | Level 3 partial | Add device discovery, safe scenes, confirmation for locks/doors, state verification |
| Communication | Email, WhatsApp, Slack/Notion/Linear/GitHub/Jira, Twilio/Asterisk | Level 3 partial | Unified outbox with explicit send confirmation and delivery proof |
| Proactive companion | Health, break, battery, curiosity, decisions in `jarvis.py:3969-4760` | Level 3 partial | Add user-configurable proactivity, quiet hours, explainable suggestions, no nagging |
| Interactive 3-D HUD | Tkinter 2-D arc reactor (`jarvis_core/hud.py`) | Not Level 4 | Add optional WebGL/Three.js HUD in an embedded webview; keep Tkinter as fallback |
| Robotics | None | Not Level 4 | Add adapter interface + simulator + emergency stop + motion confirmation; real hardware only when configured |
| Real sensors | PC telemetry and screenshots only | Not Level 4 | Add sensor abstraction with explicit `simulated`/`real` labels; never present simulated data as real |
| Self-diagnostics | Dependency, internet, Gemini, audio device count (`jarvis_core/diagnostics.py`) | Level 3 partial | Add end-to-end mic/speaker/Gemini/TTS/power tests, capability report, repair hints |
| Voice stack | RMS VAD, mic boost, MFCC convenience lock | Level 3 partial | Optional AEC/NS, confidence, barge-in, hardware-aware fallback |
| Security | DPAPI secrets, JSONL audit, safe mode, per-call guards | Level 3 partial | Critical-action nonce, encrypted Device Link, rate limiting, permission levels |

---

## 7. Security and privacy audit

Existing positives:

- Gemini key is DPAPI-protected by default (`jarvis_config.py:40-63`,
  `:144-240`); environment fallback is supported without hardcoding a key.
- Secrets are protected with DPAPI in `core.protect_secret()` /
  `unprotect_secret()` (`jarvis_core/core.py:292-335`); base64 fallback is
  explicitly only obfuscation.
- Audit log is local JSONL (`jarvis_core/core.py:38`, `:540-554`).
- Device Link tokens are random, constant-time compared, and DPAPI-protected at
  rest (`jarvis_core/device_link.py:167-184`).
- Safe mode defaults on (`jarvis_core/core.py:56-57`, `:522-537`).

Gaps:

- Device Link has no TLS, no replay protection beyond the bearer token, and no
  rate limiting.
- The audit log is plaintext and can contain command/argument text.
- Critical confirmations are model-mediated.
- Remote phone/Asterisk commands can reach the same command hook; high-risk
  filtering is textual (`jarvis_core/phone_line.py:279`) and not a nonce.
- No permission-level model (guest/user/admin/robot) and no per-capability
  scopes.
- No encrypted remote path or documented VPN/tunnel requirement.

Required:

- TLS for Device Link with certificate fingerprint pinning, or restrict it to
  loopback and require a VPN. Do not expose plain HTTP to the LAN by default.
- Rate limiting and replay-resistant request IDs.
- Permission levels and per-tool scopes.
- Redacted audit records for secrets and message bodies.
- A local emergency stop that also cancels pending power actions and robot
  motion.
- Clear UI state for microphone, remote access, recording, and active mission.

---

## 8. Proposed modular implementation plan

### Phase 0 — baseline and backups

- Tag/record `3091074` as the upgrade baseline.
- Keep a source archive before each phase.
- Run `compileall`, the full unit suite, and a smoke script before and after
  every phase.
- Never disable a failing test; fix the code or document the real limitation.

### Phase 1 — power and critical-action safety (P0)

New module: `jarvis_core/power.py`.

- Parse local power intents.
- Pending nonce + explicit confirmation phrase.
- Local trusted-gesture/session check.
- Exact argv:
  - `shutdown.exe /s /t 0`
  - `shutdown.exe /r /t 0`
  - `shutdown.exe /a`
- Never `/f` by default.
- Audit blocked, confirmed, executed, failed, and cancelled.
- Reject remote power commands without local approval.
- Fix `_is_exit_command()` so bare `shutdown` is not a Jarvis exit.
- Remove the `confirmed=True` shortcut in `system_operation()`.
- Extend dangerous PowerShell/terminal classification.
- Add tests with a fake subprocess runner; never perform a real shutdown during
  automated tests.

### Phase 2 — shared NLU and command confidence

New module: `jarvis_core/nlu.py`.

- Normalisation, filler removal, correction handling.
- Structured local intents.
- `clear` / `clarify` / `reject` confidence result.
- Preserve Gemini routing for open-ended requests.
- Test English, Roman Urdu, Urdu script, mixed language, fillers, pauses,
  corrections, and incomplete sentences.

### Phase 3 — voice front-end and barge-in

New modules: `jarvis_core/audio_frontend.py`, optional AEC/NS adapters.

- Device capability detection.
- Virtual/loopback input warning.
- VAD + optional WebRTC AEC + noise suppression.
- Speaker-confidence gating.
- Voice barge-in with echo-tail guard.
- Music-mode diagnostic and honest fallback.
- Tests with synthetic PCM and mocked playback; real mic tests only with user
  present.

### Phase 4 — critical-action coverage and permission levels

- Central critical-action registry.
- Nonce-based confirmation for deletes, sends, purchases, admin changes,
  forced shutdown, and robot motion.
- Per-source permissions (local HUD, local voice, phone, remote).
- Audit redaction.

### Phase 5 — encrypted remote access

- TLS or VPN-only Device Link.
- Certificate pinning and fingerprint display.
- Rate limiting and replay protection.
- Remote power/robot commands require local approval.

### Phase 6 — Level 3 completion

- Mission checkpoints and permission gates.
- Visual intelligence improvements with honest local/remote split.
- Smart-home state verification.
- Unified outbox with delivery proof.
- Configurable proactive companion.
- Expanded diagnostics.

### Phase 7 — Level 4 modules

- Optional 3-D HUD in an embedded webview; Tkinter fallback stays.
- Robotics adapter interface, simulator, emergency stop, real/simulated labels.
- Sensor abstraction with explicit source labels.
- No physical motion without configured hardware and confirmation.

### Phase 8 — regression and acceptance

- Existing 90 tests plus new power, NLU, audio, security, HUD, robotics, and
  diagnostics tests.
- Simulated destructive tests only.
- Real-device QA only where hardware is present.
- Update docs with exact proven behavior and honest limits.
- Release notes must list what was not tested.

---

## 9. Mandatory acceptance tests

### Power

- `shutdown` → confirmation prompt, no process exit.
- `confirm shutdown` → exactly `shutdown.exe /s /t 0`, no `/f`.
- `restart` → confirmation, exactly `shutdown.exe /r /t 0`.
- `cancel shutdown` → exactly `shutdown.exe /a`.
- model cannot self-confirm.
- safe mode off does not bypass critical confirmation.
- remote Device Link power request is rejected without local approval.
- failed subprocess returns an honest failure, not "done".
- automated tests use a fake runner; no real reboot/shutdown.

### Sensitive actions

- delete, overwrite, send message/email, purchase, admin change, forced
  shutdown, and robot motion all require explicit confirmation.
- a bare `yes` does not satisfy a critical action.
- confirmation expires and cannot be replayed.

### Voice

- wake word starts a session; follow-up commands need no wake word.
- filler/correction/incomplete-sentence cases.
- barge-in stops TTS when supported; otherwise the UI states the limitation.
- music playing through speakers does not execute a sensitive command from a
  singer/TV; low confidence asks or rejects.
- virtual/loopback mic is never used silently for sensitive commands.
- mic mute, device picker, and status are truthful.

### Level 3/4

- mission plan/step/report and failure honesty.
- visual action only claims what the screenshot proves.
- smart-home state is verified or reported as unverified.
- 3-D HUD is optional and falls back cleanly.
- robotics simulator runs without hardware; real adapter requires explicit
  configuration and confirmation.
- sensors are labelled `simulated` or `real`.
- diagnostics report actual capabilities, not aspirational ones.

---

## 10. Honest boundaries

- This PC has no dedicated microphone array or hardware AEC. Music-through-
  speakers separation is therefore best-effort, not guaranteed.
- The current default input is a virtual cable, not a physical microphone. The
  upgrade must detect and warn about this.
- MFCC voice lock is a convenience similarity check, not biometric security.
- Gemini remains required for open-ended reasoning; local commands must not
  wait for it, but local parsing must not pretend to understand everything.
- No 3-D HUD, robot, or sensor feature may be called real until it has a real
  adapter and a real test.
- The Mobile v2.3.5 line remains separate and is not part of this PC audit.
