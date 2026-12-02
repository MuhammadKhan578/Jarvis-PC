"""Deterministic local power control for Jarvis.

This module owns the fast path for PC shutdown, restart, sleep, lock and cancel.
It exists because the legacy ``power_action`` tool trusted a model-supplied
boolean and used a 30 second Windows timer, while the spoken word "shutdown"
used to exit Jarvis itself.

Design rules:

* Never wait for Gemini for a power command.
* A critical power action needs a fresh local request followed by an explicit
  confirmation phrase.  The model cannot mint that confirmation.
* Remote callers (phone, Asterisk, Device Link) never execute local power
  actions; a local approval step must add that capability later.
* Use ``/t 0`` and never ``/f`` by default.
* Report success only when the OS command returned 0.
* Every request, block, success and failure is audited.
"""
from __future__ import annotations

import re
import subprocess
import time

from . import core

PENDING_TTL = 30.0

COMMANDS = {
    "shutdown": ["shutdown.exe", "/s", "/t", "0"],
    "restart": ["shutdown.exe", "/r", "/t", "0"],
    "cancel": ["shutdown.exe", "/a"],
    "sleep": ["rundll32.exe", "powrprof.dll", "SetSuspendState", "0,1,0"],
    "lock": ["rundll32.exe", "user32.dll", "LockWorkStation"],
}

_PENDING: dict[str, dict] = {}

_STRIP = re.compile(r"\b(?:please|plz|sir|yaar|yar|abhi|jaldi|zara)\b", re.I)

# Reusable trailing words.  A command can have several of them ("shutdown pc
# now"), so every pattern uses a repeatable group instead of a single optional
# suffix.
_SUFFIX = (r"(?:\s+(?:the|my|pc|computer|windows|system|screen|now|abhi|"
           r"karo|kardo|kar\s+do|kar\s+dein|kar\s+den|kar|do))*")

_SHUTDOWN = re.compile(
    r"^(?:"
    rf"(?:shutdown|shut\s+down){_SUFFIX}"
    rf"|(?:pc|computer|windows|system){_SUFFIX}\s+(?:shutdown|shut\s+down){_SUFFIX}"
    rf"|(?:turn\s+off|power\s+off|switch\s+off)\s+(?:the\s+)?"
    rf"(?:pc|computer|windows|system){_SUFFIX}"
    rf"|shut\s+(?:the\s+)?(?:pc|computer|windows|system)\s+down{_SUFFIX}"
    r"|(?:pc|computer)\s+(?:ko\s+)?(?:band|off)\s+"
    r"(?:karo|kar\s+do|kardo|kar\s+dein|kar\s+den)"
    r")$"
)
_RESTART = re.compile(
    r"^(?:"
    rf"(?:restart|reboot){_SUFFIX}"
    rf"|(?:pc|computer|windows|system){_SUFFIX}(?:restart|reboot){_SUFFIX}"
    r")$"
)
_SLEEP = re.compile(
    r"^(?:"
    # An explicit PC target is required: bare "sleep" is not a power command
    # and "go to sleep" belongs to Jarvis standby.
    rf"(?:pc|computer|system){_SUFFIX}\s+(?:sleep|suspend){_SUFFIX}"
    rf"|(?:sleep|suspend)\s+(?:pc|computer|system){_SUFFIX}"
    r"|(?:pc|computer|system)\s+ko\s+(?:sleep|suspend)\s+"
    r"(?:karo|kar\s+do|kardo|kar\s+dein|kar\s+den)"
    r")$"
)
_LOCK = re.compile(
    r"^(?:"
    rf"(?:lock|lock\s+screen){_SUFFIX}"
    rf"|(?:pc|computer|windows|screen){_SUFFIX}\s+(?:lock|lock\s+karo){_SUFFIX}"
    r")$"
)
_CANCEL = re.compile(
    r"^(?:(?:cancel|abort|stop)\s+(?:the\s+)?(?:pc\s+)?(?:shutdown|restart|reboot|power)"
    r"|(?:shutdown|restart|reboot)\s+(?:cancel|abort))$"
)
_CONFIRM = re.compile(
    r"^(?:(?:yes\s+)?(?:confirm|confirmed)\s+(?:the\s+)?(?:pc\s+)?"
    r"(shutdown|restart|reboot|sleep)"
    r"|(shutdown|restart|reboot|sleep)\s+(?:confirm|confirmed)"
    r"|confirm\s+power\s+(shutdown|restart|reboot|sleep))$"
)


def _norm(text: str) -> str:
    # Keep word separators: "shut-down" and "shut down" must both normalise to
    # the same two-word form, while "shutdown" stays one word.
    t = (text or "").lower().replace("-", " ")
    t = re.sub(r"[^\w\s]", " ", t)
    t = _STRIP.sub(" ", t)
    return re.sub(r"\s+", " ", t).strip()


def _say(en: str, roman: str = "", urdu: str = "") -> None:
    try:
        core.say_lang(en, roman or en, urdu or en)
    except Exception:
        try:
            core.say(en)
        except Exception:
            pass


def reset_pending() -> None:
    """Forget any pending request.  Used by tests and by an emergency stop."""
    _PENDING.clear()


def pending_action() -> str:
    for action, rec in list(_PENDING.items()):
        if time.time() <= float(rec.get("expires") or 0):
            return action
        _PENDING.pop(action, None)
    return ""


def _request_messages(action: str) -> tuple[str, str, str]:
    if action == "restart":
        return (
            "Confirm PC restart? Say 'confirm restart'. Nothing has been done yet.",
            "PC restart confirm karein? 'confirm restart' bolein. Abhi kuch nahi kiya gaya.",
            "کیا پی سی ری اسٹارٹ کریں؟ 'confirm restart' کہیں۔ ابھی کچھ نہیں کیا گیا۔",
        )
    if action == "sleep":
        return (
            "Confirm PC sleep? Say 'confirm sleep'. Nothing has been done yet.",
            "PC ko sleep confirm karein? 'confirm sleep' bolein. Abhi kuch nahi kiya gaya.",
            "کیا پی سی کو سلیپ کریں؟ 'confirm sleep' کہیں۔ ابھی کچھ نہیں کیا گیا۔",
        )
    return (
        "Confirm PC shutdown? Say 'confirm shutdown'. Nothing has been done yet.",
        "PC shutdown confirm karein? 'confirm shutdown' bolein. Abhi kuch nahi kiya gaya.",
        "کیا پی سی شٹ ڈاؤن کریں؟ 'confirm shutdown' کہیں۔ ابھی کچھ نہیں کیا گیا۔",
    )


def request(action: str) -> str:
    """Start a timed local confirmation.  Does not execute anything."""
    action = (action or "").lower().strip()
    if action not in ("shutdown", "restart", "sleep"):
        return f"Unknown power action '{action}'."
    _PENDING.clear()
    _PENDING[action] = {"requested": time.time(), "expires": time.time() + PENDING_TTL}
    core.audit("power_request", action, "confirmation requested", risk="high")
    return _request_messages(action)[0]


def confirm(action: str) -> str:
    """Execute a previously requested critical action after an explicit phrase."""
    action = (action or "").lower().strip()
    rec = _PENDING.get(action)
    if not rec:
        core.audit("power_confirm", action, "blocked: no pending request", risk="high")
        return ("No pending PC {} request. Say '{}' first. Nothing has been done yet."
                .format(action or "power", action or "shutdown"))
    if time.time() > float(rec.get("expires") or 0):
        _PENDING.pop(action, None)
        core.audit("power_confirm", action, "blocked: confirmation expired", risk="high")
        return (f"The PC {action} confirmation expired. Say '{action}' again. "
                "Nothing has been done yet.")
    _PENDING.pop(action, None)
    return execute(action)


def cancel() -> str:
    """Cancel a Windows shutdown/restart countdown, if one exists."""
    return execute("cancel")


def execute(action: str, runner=None) -> str:
    """Run one exact OS power command and report the real result."""
    action = (action or "").lower().strip()
    argv = COMMANDS.get(action)
    if not argv:
        return f"Unknown power action '{action}'."
    runner = runner or subprocess.run
    try:
        result = runner(argv, timeout=15, capture_output=True, text=True)
        code = int(getattr(result, "returncode", 1))
        stdout = str(getattr(result, "stdout", "") or "")
        stderr = str(getattr(result, "stderr", "") or "")
    except Exception as exc:
        core.audit("power_" + action, " ".join(argv), f"failed: {exc}", risk="high")
        return f"Power action failed: {exc}"
    detail = (stderr + " " + stdout).strip()
    if code != 0:
        core.audit("power_" + action, " ".join(argv),
                   f"failed ({code}): {detail[:240]}", risk="high")
        return f"Power action failed ({code}): {detail[:240] or 'Windows refused it.'}"
    core.audit("power_" + action, " ".join(argv), "success", risk="high")
    if action == "shutdown":
        return "Shutdown command issued. Windows is shutting down now."
    if action == "restart":
        return "Restart command issued. Windows is restarting now."
    if action == "sleep":
        return "Sleep command issued. Windows is going to sleep now."
    if action == "lock":
        return "PC locked."
    return "Pending Windows shutdown or restart was cancelled."


def run_action(action: str, confirmed: bool = False) -> str:
    """Tool-facing entry point for the legacy ``power_action`` tool.

    A model may ask for a shutdown, but it can never execute or confirm one.
    Critical actions are executed only by ``confirm()`` from the local
    ``command_hook`` path after an explicit spoken/typed confirmation phrase.
    Lock and cancel are safe to run directly.
    """
    action = (action or "").lower().strip()
    if action == "lock":
        return execute("lock")
    if action == "cancel":
        return cancel()
    if action in ("shutdown", "restart", "sleep"):
        core.audit("power_tool", action,
                   "blocked: a tool cannot confirm a critical power action",
                   risk="high")
        return ("CONFIRMATION REQUIRED: " + _request_messages(action)[0] +
                " Ask the local user to say it; a tool or model cannot approve it.")
    return "Unknown power action. Use lock, sleep, restart, shutdown or cancel."


def _detect_action(t: str) -> str:
    if "jarvis" in t.split():
        return ""  # "shutdown jarvis" / "exit jarvis" remains a process exit
    if _SHUTDOWN.match(t):
        return "shutdown"
    if _RESTART.match(t):
        return "restart"
    if _SLEEP.match(t):
        return "sleep"
    if _LOCK.match(t):
        return "lock"
    return ""


def _detect_confirm(t: str) -> str:
    m = _CONFIRM.match(t)
    if not m:
        return ""
    action = next((g for g in m.groups() if g), "")
    if action == "reboot":
        action = "restart"
    return action


def command_hook(text: str, g: dict | None = None) -> bool:
    """Fast local power hook.  True means the command was handled."""
    t = _norm(text)
    if not t:
        return False
    source = core.command_source()

    if _CANCEL.match(t):
        if source != "local":
            core.audit("power_cancel", t, "blocked: remote power cancel", risk="high")
            _say("Remote power commands are blocked. A local user must approve them.",
                 "Remote power command block hai. Local user ki approval zaroori hai.",
                 "ریموٹ پاور کمانڈ بلاک ہے۔ لوکل صارف کی منظوری ضروری ہے۔")
            return True
        result = cancel()
    else:
        confirmed = _detect_confirm(t)
        if confirmed:
            if source != "local":
                core.audit("power_confirm", confirmed, "blocked: remote confirmation", risk="high")
                _say("Remote power commands are blocked. A local user must approve them.",
                     "Remote power command block hai. Local user ki approval zaroori hai.",
                     "ریموٹ پاور کمانڈ بلاک ہے۔ لوکل صارف کی منظوری ضروری ہے۔")
                return True
            result = confirm(confirmed)
        else:
            action = _detect_action(t)
            if not action:
                return False
            if source != "local":
                core.audit("power_request", action, "blocked: remote power request", risk="high")
                _say("Remote power commands are blocked. A local user must approve them.",
                     "Remote power command block hai. Local user ki approval zaroori hai.",
                     "ریموٹ پاور کمانڈ بلاک ہے۔ لوکل صارف کی منظوری ضروری ہے۔")
                return True
            if action == "lock":
                result = execute("lock")
            else:
                result = request(action)

    if result.startswith(("Shutdown command", "Restart command", "Sleep command")):
        _say(result, result, result)
    elif result.startswith("PC locked"):
        _say("PC locked, sir.", "PC lock kar diya, sir.", "پی سی لاک کر دیا، سر۔")
    elif result.startswith("Pending Windows"):
        _say(result, "Pending Windows shutdown cancel kar diya.", "پینڈنگ ونڈوز شٹ ڈاؤن منسوخ کر دیا۔")
    elif result.startswith("Confirm PC"):
        action = _detect_action(t)
        en, roman, urdu = _request_messages(action)
        _say(en, roman, urdu)
    else:
        _say(result, result, result)
    return True


# Re-exported for tests that want to inspect the exact argv without running it.
def commands() -> dict[str, list[str]]:
    return {k: list(v) for k, v in COMMANDS.items()}
