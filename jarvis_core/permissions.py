"""One central registry for critical actions.

The language model may *ask* for a critical action, but it must never be able
to approve its own request.  This module classifies the risky tool calls that
already exist across the codebase, blocks remote approval, and provides
short-lived one-time approval codes that only a local phrase can approve.

Two modes:

* default (compatible) - ``core.guard`` keeps its existing behaviour, but a
  non-local caller can never use ``confirmed=True`` on a critical action.
* strict (``critical_approval`` config) - a critical action additionally needs
  a local one-time code: the user says ``approve <code>`` before the tool is
  retried with ``confirmed=True``.

This is an application-level guard, not an operating-system security boundary
and not biometric proof.
"""
from __future__ import annotations

import hashlib
import re
import secrets
import threading
import time

from . import core

TTL_SECONDS = 120.0
CONFIG_KEY = "critical_approval"

_LOCK = threading.Lock()
_TOKENS: dict[str, dict] = {}

# These may never be approved by phone, Asterisk or Device Link, even if the
# remote channel itself is authenticated.  They stay local-only.
LOCAL_ONLY_CLASSES = {"power", "robot_move"}

# class -> (permission level, human label)
CRITICAL_CLASSES = {
    "power": ("admin", "PC power (shutdown/restart/sleep)"),
    "file_delete": ("user", "delete or overwrite a file"),
    "message_send": ("user", "send a message or email"),
    "purchase": ("admin", "purchase, order or payment"),
    "admin_change": ("admin", "administrative system change"),
    "robot_move": ("user", "physical robot movement"),
}

_PATTERNS = (
    (re.compile(r"^(?:power|system_operation:power)$", re.I), "power"),
    (re.compile(r"file_operation:(?:delete|overwrite|batch_rename|organize)", re.I),
     "file_delete"),
    (re.compile(r"(?:send_email|email_operation:send|phone_line_call|"
                r"asterisk_call|phone_agent_operation:call|sms)", re.I),
     "message_send"),
    (re.compile(r"(?:commerce_operation:(?:order|cart_checkout|pay)|"
                r"purchase|checkout)", re.I), "purchase"),
    (re.compile(r"(?:system_operation:(?:kill|clean_temp|recycle_bin)|"
                r"mcp_operation:remove_server|schedule_operation:(?:remove|clear))",
                re.I), "admin_change"),
    (re.compile(r"robotics?:?move|robot_move", re.I), "robot_move"),
)


def classify(tool: str) -> str:
    """Return the critical class for a tool name, or ``""`` when not critical."""
    name = str(tool or "").strip()
    for pattern, clazz in _PATTERNS:
        if pattern.search(name):
            return clazz
    return ""


def strict_mode() -> bool:
    try:
        return bool(core.config_get(CONFIG_KEY, False))
    except Exception:
        return False


def set_strict_mode(on: bool) -> bool:
    core.save_config({CONFIG_KEY: bool(on)})
    core.audit("critical_approval", "strict" if on else "compatible",
               "saved", risk="high")
    return bool(on)


def _digest(clazz: str, detail: str) -> str:
    raw = f"{clazz}\x00{detail or ''}".encode("utf-8", "replace")
    return hashlib.sha256(raw).hexdigest()


def _purge(now: float | None = None) -> None:
    now = time.time() if now is None else now
    for code, rec in list(_TOKENS.items()):
        if now > float(rec.get("expires") or 0) or rec.get("used"):
            _TOKENS.pop(code, None)


def request(clazz: str, detail: str = "", source: str | None = None) -> dict:
    """Create a one-time approval code for a local user to read out."""
    clazz = str(clazz or "").strip().lower()
    source = source or core.command_source()
    if clazz not in CRITICAL_CLASSES:
        return {"ok": False, "message": f"Unknown critical class '{clazz}'."}
    if source != "local":
        core.audit("critical_request", clazz,
                   f"blocked: remote source {source}", risk="high")
        return {"ok": False,
                "message": "Critical actions can only be approved locally on this PC."}
    code = secrets.token_hex(3).upper()
    now = time.time()
    with _LOCK:
        _purge(now)
        _TOKENS[code] = {
            "class": clazz,
            "digest": _digest(clazz, detail),
            "created": now,
            "expires": now + TTL_SECONDS,
            "approved": False,
            "used": False,
        }
    core.audit("critical_request", clazz, f"code {code} issued", risk="high")
    return {"ok": True, "code": code, "seconds": int(TTL_SECONDS),
            "class": clazz,
            "message": f"Local approval required. Say 'approve {code}' within "
                       f"{int(TTL_SECONDS)} seconds. Nothing has been done yet."}


def approve(code: str, source: str | None = None) -> str:
    """Mark a code approved.  Local phrase path only."""
    code = str(code or "").strip().upper()
    source = source or core.command_source()
    if source != "local":
        core.audit("critical_approve", code, "blocked: remote approval", risk="high")
        return "Only the local user can approve a critical action."
    now = time.time()
    with _LOCK:
        _purge(now)
        rec = _TOKENS.get(code)
        if not rec:
            return "That approval code is unknown or expired. Nothing was approved."
        rec["approved"] = True
    core.audit("critical_approve", rec["class"], f"code {code} approved", risk="high")
    return (f"Approved for {CRITICAL_CLASSES[rec['class']][1]}. "
            "It is valid once and expires soon.")


def consume(clazz: str, detail: str, code: str | None = None) -> bool:
    """Consume a matching approved code.  Returns True only once."""
    clazz = str(clazz or "").strip().lower()
    now = time.time()
    digest = _digest(clazz, detail)
    with _LOCK:
        _purge(now)
        candidates = ([code.upper()] if code else list(_TOKENS))
        for key in candidates:
            rec = _TOKENS.get(key)
            if not rec:
                continue
            if not rec.get("approved") or rec.get("used"):
                continue
            if rec.get("class") != clazz or rec.get("digest") != digest:
                continue
            rec["used"] = True
            _TOKENS.pop(key, None)
            core.audit("critical_consume", clazz, "one-time approval used",
                       risk="high")
            return True
    return False


def check_guard(tool: str, confirmed: bool, detail: str) -> str | None:
    """Hook for ``core.guard``.  ``None`` means no extra block."""
    clazz = classify(tool)
    if not clazz:
        return None
    source = core.command_source()
    if confirmed and source != "local":
        if clazz not in LOCAL_ONLY_CLASSES:
            # Remote authenticated channels (a verified phone call, a paired
            # Device Link) keep their existing ability to confirm messaging or
            # purchases.  Power and robot movement never leave this PC.
            return None
        core.audit(tool, detail,
                   f"blocked: remote confirmation from {source}", risk="high")
        return ("REMOTE APPROVAL BLOCKED: " + detail + " Nothing has been done. "
                "Only the local user on this PC can approve a critical action.")
    if confirmed and strict_mode() and not consume(clazz, detail):
        code = request(clazz, detail, source="local")
        core.audit(tool, detail, "blocked: strict approval code missing", risk="high")
        if code.get("ok"):
            return ("LOCAL APPROVAL REQUIRED: " + detail +
                    f" Nothing has been done yet. Say 'approve {code['code']}', "
                    "then retry.")
        return ("LOCAL APPROVAL REQUIRED: " + detail +
                " Nothing has been done yet. A local approval code could not be issued.")
    return None


def pending() -> list[dict]:
    now = time.time()
    with _LOCK:
        _purge(now)
        return [{"code": code, "class": rec["class"],
                 "seconds_left": int(max(0, rec["expires"] - now)),
                 "approved": bool(rec.get("approved"))}
                for code, rec in _TOKENS.items()]


def clear() -> None:
    with _LOCK:
        _TOKENS.clear()


def operation(action: str = "status", class_name: str = "", detail: str = "") -> str:
    """Tool-facing entry point.  It can request and report, never approve."""
    a = (action or "status").strip().lower()
    if a in ("status", "show"):
        rows = ["Critical approval mode: " +
                ("strict (one-time local code)" if strict_mode() else
                 "compatible (local confirmation phrase)")]
        for name, (level, label) in sorted(CRITICAL_CLASSES.items()):
            rows.append(f"- {name} [{level}]: {label}")
        items = pending()
        if items:
            rows.append("Pending codes:")
            for item in items:
                rows.append(f"- {item['code']} {item['class']} "
                            f"{item['seconds_left']}s approved={item['approved']}")
        else:
            rows.append("No pending approval codes.")
        return "\n".join(rows)
    if a in ("request", "code"):
        result = request(class_name, detail)
        return str(result.get("message") or result)
    if a in ("strict", "enable"):
        if core.command_source() != "local":
            return "Only the local user can change approval mode."
        set_strict_mode(True)
        return "Strict critical approval is on."
    if a in ("compatible", "disable"):
        if core.command_source() != "local":
            return "Only the local user can change approval mode."
        set_strict_mode(False)
        return "Strict critical approval is off; local confirmation is still required."
    if a in ("clear", "reset"):
        if core.command_source() != "local":
            return "Only the local user can clear approval codes."
        clear()
        return "Pending approval codes cleared."
    return "Unknown permission action. Use status, request, strict, compatible or clear."


def permission_operation(action: str = "status", class_name: str = "",
                         detail: str = "") -> str:
    """Tool entry point.  The model can request/report, never approve."""
    return operation(action, class_name, detail)
