# PC power control

This page describes the deterministic power path added after the v2.4.6 audit.
It replaces the old behaviour where a spoken `shutdown` closed Jarvis itself and
the model-facing power tool used a 30-second Windows timer.

## What changed

- Bare `shutdown` / `shut down` now means **PC shutdown**, not Jarvis exit.
- `exit jarvis`, `quit jarvis`, `terminate jarvis`, `terminate system`,
  `shutdown jarvis` and `jarvis shutdown` still close only the assistant.
- The power fast path never waits for Gemini.
- A critical power action needs two local turns: a request, then an explicit
  confirmation phrase. The model cannot mint the confirmation.
- The 30-second timer is gone. Commands use `/t 0` and never `/f` by default.
- Success is reported only when Windows returned exit code `0`.
- Blocked requests, confirmations, failures and successes are written to the
  local audit log.

## Spoken / typed forms

| You say | What happens |
|---|---|
| `shutdown`, `shut down`, `shutdown pc now`, `turn off the pc`, `shut the pc down`, `pc shutdown karo`, `computer ko band karo` | Asks for confirmation. Nothing is executed yet. |
| `confirm shutdown`, `shutdown confirm`, `yes confirm shutdown` | Runs `shutdown.exe /s /t 0` once. |
| `restart`, `reboot`, `restart the pc`, `pc restart karo` | Asks for confirmation. |
| `confirm restart`, `confirm reboot` | Runs `shutdown.exe /r /t 0` once. |
| `sleep pc`, `pc sleep`, `suspend pc` | Asks for confirmation. Bare `sleep` and `go to sleep` are **not** PC power commands. |
| `confirm sleep` | Runs the Windows suspend command once. |
| `lock`, `lock screen`, `lock pc`, `pc lock` | Locks the PC immediately. Locking is not destructive. |
| `cancel shutdown`, `abort restart`, `stop power` | Runs `shutdown.exe /a` and reports the real result. |

`yes` on its own never confirms a power action. The action name must be present.
A confirmation expires after 30 seconds and can be used only once.

## Exact commands

```text
shutdown  shutdown.exe /s /t 0
restart   shutdown.exe /r /t 0
cancel    shutdown.exe /a
sleep     rundll32.exe powrprof.dll,SetSuspendState 0,1,0
lock      rundll32.exe user32.dll,LockWorkStation
```

No `/f` is used. There is no automatic forced shutdown, and no forced shutdown
is exposed as a normal command.

## Trust boundary

- **Local** voice, HUD and typed input may request and confirm.
- **Phone, Asterisk and Device Link** are marked non-local. They cannot request,
  confirm or cancel a PC power action. A future local-approval UI must be added
  before remote power is allowed.
- The confirmation phrase is an intent check, not biometric authentication. The
  security boundary is the local Windows session plus the explicit second turn.
  It prevents a model, a TV/lyrics, or a remote caller from turning one phrase
  into a shutdown; it does not prove who is sitting at the keyboard.
- `Ctrl+Alt+S` (emergency stop) clears any pending power confirmation. It does
  not try to reverse a power command that Windows has already started.

## Honest limits

- `/t 0` means Windows may begin immediately. `shutdown /a` cannot always stop
  an already-started shutdown; the reply says what really happened.
- A local program with access to the same command hook can issue a request, but
  it still cannot bypass the second explicit confirmation turn.
- Windows can refuse the command (policy, permissions). That failure is reported
  with the real exit code and message; it is never called success.
- `hibernate` is not exposed through this path. `sleep` uses Windows suspend and
  may resume differently depending on the PC's power configuration.

## Tests

`tests/test_power_safety.py` covers the exact argv, the two-turn flow,
single-use and expiring confirmations, honest failures, tool self-confirmation
blocking, safe-mode bypass blocking, remote blocking, `yes` rejection, cancel,
and the exit-versus-power separation. The tests replace the OS runner with a
fake; no real shutdown or restart is performed.
