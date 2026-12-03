# Level 3 / Level 4 upgrade status

Baseline: `v2.4.6`, commit `30910749f7c7c781b64d109f7a7fa1bfbad7a116`.
A source archive of the baseline is kept outside the repository at
`C:\Users\Shahid\Desktop\Jarvis-PC-v2.4.6-baseline-3091074.zip`.

The work is additive. Existing modules are preserved.

## Phase 0 - baseline and backup

Done.

- Clean baseline commit and working tree recorded.
- Baseline zip created from the exact commit.
- `compileall`, the full unit suite and `pip check` were run before changes.

## Phase 1 - power and critical-action safety

Done for PC power.

- New `jarvis_core/power.py`.
- Bare `shutdown` no longer exits Jarvis; explicit `exit jarvis` still does.
- Two-turn local request/confirmation with a 30-second, single-use pending
  record.
- Model-facing `power_action` can never execute or confirm a critical action.
- `system_operation` no longer forwards a hard-coded `confirmed=True`.
- Exact commands use `/t 0`, never `/f`.
- Phone, Asterisk and Device Link are marked non-local and blocked.
- `Ctrl+Alt+S` clears pending power confirmation.
- Dangerous PowerShell patterns now include `Stop-Computer`,
  `Restart-Computer`, `shutdown -s/-r`, `ExitWindowsEx` and `logoff`.
- 21 new tests in `tests/test_power_safety.py`; no real shutdown is executed.

## Phase 2 - shared natural-language clean-up

Partial.

Implemented in `jarvis_core/nlu.py` and wired into the speech transcript path:

- hesitation/filler removal that keeps a lone answer word (`yes`, `no`, `ok`,
  `acha`, `stop`, `cancel`);
- repeated command-word collapse;
- common misheard wake-word repairs;
- a few Roman-Urdu spelling repairs;
- correction markers that return the replacement command;
- incomplete-sentence and pronoun-only detection;
- English, Roman Urdu, Urdu-script and mixed-language tests (27).

Not done yet:

- a pending-intent correction state shared with the command router;
- replacing the per-command filler tables with this module everywhere;
- confidence-gated execution after Gemini/local routing.

The module is conservative and never invents an intent. Open-ended requests
still go to Gemini.

## Phase 3 - voice front-end and barge-in

Partial and deliberately honest.

Implemented:

- `jarvis_core/audio_frontend.py` classifies input as virtual, phone, array,
  headset, USB or unknown.
- Virtual/loopback inputs are marked as untrusted for commands.
- Hardware AEC is reported as `none detected` unless the device name explicitly
  advertises a speakerphone/array; a plain "Microphone Array" is not assumed to
  cancel echoes.
- Real-time music/vocal separation is always reported as not implemented.
- Diagnostics includes a "Voice front-end" row and a detailed audio report with
  recommendations.
- The HUD microphone picker labels virtual inputs `[VIRTUAL - NOT TRUSTED]`.
- The microphone startup log warns when the selected input is virtual/loopback.
- An idle active session returns to standby after 3 minutes without a command,
  so a TV/lyric cannot keep issuing commands indefinitely.

Not done:

- acoustic echo cancellation;
- noise suppression;
- music/speech separation;
- voice barge-in (the hotkey remains the real interruption path);
- local wake-word detection;
- calibrated confidence-based execution.

See `docs/VOICE_LIMITS.md` for the mandatory music-through-speakers result.

## Phase 4 - critical-action coverage and permission levels

Partial.

- Power is protected by the new nonce-style confirmation and local-source check.
- Robot motion has its own two-turn local confirmation, guest/user/admin
  permission level, motion guard and software emergency stop.
- Deletions, sends, purchases and admin changes still rely on the existing
  model-supplied `confirmed` flag and per-call guards.
- Audit redaction exists for secrets but not for all message bodies.

## Phase 5 - encrypted remote access

Partial, still not encrypted.

- Device Link still uses plain HTTP on `0.0.0.0:8766` over the LAN.
- Tokens are DPAPI-protected at rest but transport is not encrypted.
- Added a per-client attempt limiter for wrong pairing codes and wrong tokens
  (`jarvis_core/rate_limit.py`). It slows guessing; it is not encryption.
- No TLS pinning yet. Do not expose port 8766 to the internet.

## Phase 6 - Level 3 completion

Not started in this round.

Existing missions, visual context, smart home, communication, proactive
companion and diagnostics are preserved. Remaining work: mission checkpoints,
step-level approval, smart-home state verification, a unified outbox with
delivery proof, configurable proactivity and stronger end-to-end diagnostics.

## Phase 7 - Level 4 modules

Partial.

- The HUD remains a Tkinter 2-D arc reactor.
- Added `jarvis_core/robotics.py`: adapter interface, deterministic simulator,
  workspace/speed/step guard, local two-turn move confirmation, permission
  levels and a software emergency stop. See `docs/ROBOTICS.md`.
- Added a real `robot_operation` tool that can report, request and stop, but
  cannot confirm its own move or change permissions.
- Added `jarvis_core/sensors.py`: real `psutil` telemetry for CPU, memory,
  disk, uptime, network, battery, temperature and fans. Missing sensors are
  reported as unavailable, never invented. See `docs/SENSORS.md`.
- There is still no real robot driver, no real robot sensor bus, no SLAM and
  no certified safety function. PC telemetry and screenshots are not robot
  sensors.

## Phase 8 - regression and acceptance

Ongoing.

- Existing tests are kept; none are disabled.
- New tests: power safety, natural-language clean-up, audio capability report,
  and robotics safety.
- The full suite is run after every change.

## Known risks in the current working tree

- The new speech clean-up has unit tests but no live microphone QA in this
  round.
- The virtual-input policy warns and labels; it does not block every voice
  command from a virtual input.
- The confirmation phrase is not biometric authentication. It is a local
  two-turn intent check.
- A `shutdown /t 0` that Windows has already started may not be cancellable.
- Real music separation, barge-in and remote encryption are still missing and
  must not be described as done.
- The robotics layer defaults to a simulator. A real adapter and its hardware
  limits are not included; the software emergency stop is not a certified
  safety function.

## Recommended next order

1. Phase 2 completion: one shared normaliser for all local hooks, with a
   correction state that Gemini can also see.
2. Phase 4: central critical-action registry with a one-time confirmation token
   for delete/send/purchase/admin actions.
3. Phase 5: TLS or loopback/VPN-only Device Link with rate limiting.
4. Phase 3: optional AEC/noise-suppression adapters behind capability checks;
   only claim what the selected device can prove.
5. Level 3 completion, then an optional 3-D HUD and a real robot adapter.
