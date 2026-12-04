"""Fast, honest health snapshot for Jarvis and the PC.

Unlike :mod:`jarvis_core.diagnostics`, the default snapshot does not call the
network or Gemini.  It combines the local checks the user can act on and reports
each one as OK, WARN or FAIL with the real value and source.  A simulated
subsystem is always labelled simulated; a disconnected sensor is never counted
as healthy hardware.
"""
from __future__ import annotations

import importlib.util
import os
import time

from . import core

_WARN = "WARN"
_OK = "OK"
_FAIL = "FAIL"


def _has(module: str) -> bool:
    try:
        return importlib.util.find_spec(module) is not None
    except Exception:
        return False


def _add(checks, name, status, detail):
    checks.append({"name": name, "status": status, "ok": status != _FAIL,
                   "detail": str(detail)})


def snapshot() -> dict:
    """Collect a fast local health snapshot without network calls."""
    checks: list[dict] = []
    now = time.time()

    import sys
    _add(checks, "Python", _OK if sys.version_info >= (3, 9) else _FAIL,
         ".".join(str(n) for n in sys.version_info[:3]))

    try:
        import psutil
        vm = psutil.virtual_memory()
        disk = psutil.disk_usage(os.path.abspath(os.sep))
        cpu = psutil.cpu_percent(interval=0.05)
        _add(checks, "Memory", _FAIL if vm.percent >= 95 else
             (_WARN if vm.percent >= 88 else _OK),
             f"{vm.percent}% used, {core.human_bytes(vm.available)} free")
        _add(checks, "Disk", _FAIL if disk.percent >= 97 else
             (_WARN if disk.free < 2 * 1024 ** 3 else _OK),
             f"{core.human_bytes(disk.free)} free ({disk.percent}% used)")
        _add(checks, "CPU", _FAIL if cpu >= 97 else (_WARN if cpu >= 90 else _OK),
             f"{cpu}% now")
    except Exception as exc:
        _add(checks, "System metrics", _FAIL, f"psutil failed: {exc}")

    try:
        from . import sensors
        rows = sensors.read_all()
        real = [r for r in rows if r.get("available")]
        _add(checks, "PC sensors", _OK if real else _WARN,
             sensors.summary())
    except Exception as exc:
        _add(checks, "PC sensors", _FAIL, f"failed: {exc}")

    try:
        from . import sensor_hub
        adapters = sensor_hub.configured()
        if not adapters:
            _add(checks, "External sensors", _WARN,
                 "none configured (no external hardware is claimed)")
        else:
            rows = sensor_hub.read_all()
            real = [r for r in rows if r["available"] and not r["simulated"]]
            sim = [r for r in rows if r["simulated"]]
            off = [r for r in rows if not r["available"]]
            status = _OK if real else (_WARN if sim else _FAIL)
            _add(checks, "External sensors", status,
                 f"{len(real)} real, {len(sim)} simulated, {len(off)} disconnected")
    except Exception as exc:
        _add(checks, "External sensors", _FAIL, f"failed: {exc}")

    try:
        from . import audio_frontend
        cap = audio_frontend.capabilities(str(core.G.get("ACTIVE_MIC_NAME") or ""))
        status = _OK if cap.get("trusted_for_commands") else _WARN
        _add(checks, "Audio", status, audio_frontend.short_summary(cap))
    except Exception as exc:
        _add(checks, "Audio", _WARN, f"capability check failed: {exc}")

    try:
        from . import voice_id
        vid = voice_id.VoiceID()
        enabled = bool(getattr(vid, "enabled", False))
        enrolled = bool(vid.has_enrollment())
        if enabled and not enrolled:
            _add(checks, "Voice lock", _FAIL,
                 "enabled but no owner enrollment; voice commands will be rejected")
        elif enabled:
            _add(checks, "Voice lock", _OK, "owner voice enrolled and required")
        else:
            _add(checks, "Voice lock", _WARN, "off (any speaker can issue voice commands)")
    except Exception as exc:
        _add(checks, "Voice lock", _WARN, f"could not read voice lock: {exc}")

    try:
        from . import power
        quick = power.quick_shutdown_enabled()
        _add(checks, "Quick shutdown", _OK if not quick else _WARN,
             "on: verified owner + high confidence can shut down in one turn"
             if quick else "off: 'confirm shutdown' is required")
    except Exception as exc:
        _add(checks, "Quick shutdown", _WARN, f"failed: {exc}")

    try:
        from . import permissions
        strict = permissions.strict_mode()
        _add(checks, "Critical approval", _OK,
             "strict: one-time local code" if strict else
             "compatible: local confirmation; remote power/robot blocked")
    except Exception as exc:
        _add(checks, "Critical approval", _FAIL, f"failed: {exc}")

    try:
        from . import device_link
        status = device_link.status_info()
        if status["running"] and not status["tls"]:
            _add(checks, "Device Link", _WARN,
                 f"running on plain HTTP port {status['port']}; enable TLS")
        elif status["running"]:
            _add(checks, "Device Link", _OK,
                 f"running with HTTPS on port {status['port']}")
        else:
            _add(checks, "Device Link", _OK, "stopped")
    except Exception as exc:
        _add(checks, "Device Link", _WARN, f"failed: {exc}")

    try:
        from . import robotics
        ctrl = robotics.controller()
        text = ctrl.status_text()
        simulated = any(getattr(a, "is_simulated", False) for a in ctrl.adapters)
        _add(checks, "Robotics", _OK,
             ("SIMULATED ONLY - " if simulated else "") + core.truncate(text, 160))
    except Exception as exc:
        _add(checks, "Robotics", _WARN, f"failed: {exc}")

    try:
        from . import agent
        jobs = agent._load_schedule()
        _add(checks, "Scheduler", _OK, f"{len(jobs)} scheduled job(s)")
    except Exception as exc:
        _add(checks, "Scheduler", _WARN, f"failed: {exc}")

    required = {"google.genai", "pyautogui", "speech_recognition", "edge_tts",
                "psutil", "pyaudio", "PIL"}
    missing = sorted(m for m in required if not _has(m))
    _add(checks, "Core packages", _FAIL if missing else _OK,
         "all present" if not missing else "missing: " + ", ".join(missing))

    failures = [c for c in checks if c["status"] == _FAIL]
    warnings = [c for c in checks if c["status"] == _WARN]
    score = max(0, 100 - 15 * len(failures) - 4 * len(warnings))
    return {"ok": not failures, "score": score, "checks": checks,
            "failures": [c["name"] for c in failures],
            "warnings": [c["name"] for c in warnings], "at": now}


def report(result: dict | None = None) -> str:
    result = result or snapshot()
    lines = [f"Health score: {result['score']}/100 "
             f"({'OK' if result['ok'] else 'attention needed'})", ""]
    for check in result["checks"]:
        lines.append(f"- [{check['status']}] {check['name']}: {check['detail']}")
    if result["failures"]:
        lines += ["", "Failures: " + ", ".join(result["failures"])]
    if result["warnings"]:
        lines += ["Warnings: " + ", ".join(result["warnings"])]
    return "\n".join(lines)


def health_operation(action: str = "status") -> str:
    """Report local health honestly and quickly.

    action:
      status / quick - fast local snapshot, no network
      deep           - also run the existing full diagnostics (internet/Gemini)
    """
    a = (action or "status").strip().lower()
    if a in ("deep", "full", "diagnostics"):
        from . import diagnostics
        result = diagnostics.run_checks(full=True)
        failed = [c["name"] for c in result["checks"] if not c["ok"]]
        return ("Deep diagnostics: " +
                ("all checks passed" if not failed else
                 "failed: " + ", ".join(failed)) + "\n\n" +
                "\n".join(f"- [{'OK' if c['ok'] else 'FAIL'}] {c['name']}: {c['detail']}"
                          for c in result["checks"]))
    if a in ("status", "quick", "show", "report"):
        return report()
    return "Unknown health action. Use status or deep."
