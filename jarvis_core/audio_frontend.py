"""Honest audio-input capability report.

This module does not implement acoustic echo cancellation, noise suppression or
music/vocal separation.  It reports what the selected device and the installed
packages can actually do, and it refuses to treat a virtual/loopback cable as a
trusted command microphone.

The point is to stop the assistant from pretending that a laptop microphone
plus speakers can separate the user from a singer or a TV.  With this hardware
that separation is not reliable, and the report says so.
"""
from __future__ import annotations

import importlib.util

_VIRTUAL_WORDS = (
    "cable", "voicemeeter", "vb-audio", "stereo mix", "sound mapper",
    "primary sound", "virtual", "loopback", "what u hear", "wave out",
)
_PHONE_WORDS = ("wo mic", "womic", "droidcam", "phone mic")
# Only devices whose product name explicitly advertises a speakerphone /
# beamforming array get an AEC hint.  A plain "Microphone Array" is usually
# just two capsules and is NOT assumed to cancel echoes.
_AEC_HINT_WORDS = (
    "jabra speak", "jabra panacast", "poly sync", "poly studio",
    "yamaha yvc", "respeaker", "intellimix", "beamforming",
    "conference speakerphone", "speakerphone",
)
_HEADSET_WORDS = ("headset", "boom mic", "lavalier", "lapel", "earset")
_USB_WORDS = ("usb", "webcam", "wireless")


def _has(module: str) -> bool:
    try:
        return importlib.util.find_spec(module) is not None
    except Exception:
        return False


def classify_input(name: str) -> str:
    """Return one of: virtual, phone, array, headset, usb, unknown."""
    low = str(name or "").lower()
    if not low:
        return "unknown"
    if any(word in low for word in _VIRTUAL_WORDS):
        return "virtual"
    if any(word in low for word in _PHONE_WORDS):
        return "phone"
    if any(word in low for word in _AEC_HINT_WORDS):
        return "array"
    if "array" in low or "microphone array" in low:
        return "array"
    if any(word in low for word in _HEADSET_WORDS):
        return "headset"
    if any(word in low for word in _USB_WORDS):
        return "usb"
    return "unknown"


def is_virtual_input(name: str) -> bool:
    """True for loopback/virtual cables.  These must never be trusted."""
    return classify_input(name) == "virtual"


def is_trusted_command_mic(name: str) -> bool:
    """Virtual/loopback inputs can feed system audio straight into STT."""
    return bool(str(name or "").strip()) and not is_virtual_input(name)


def is_trusted_for_sensitive(name: str) -> bool:
    """Sensitive commands need a real, physically close microphone."""
    if not str(name or "").strip():
        return False
    kind = classify_input(name)
    return kind in ("headset", "array", "usb", "unknown")


def _aec_hint(name: str) -> str:
    low = str(name or "").lower()
    if any(word in low for word in _AEC_HINT_WORDS):
        return "likely (device name advertises a speakerphone/array)"
    return "none detected"


def _installed_backends() -> dict:
    demucs = _has("demucs") and _has("torch")
    return {
        "software_aec": "installed" if _has("speexdsp") else "not installed",
        "noise_suppression": ("installed" if (_has("noisereduce") or _has("rnnoise"))
                              else "not installed"),
        "offline_source_separation": ("installed" if demucs else "not installed"),
        "vad_backend": ("webrtcvad installed" if _has("webrtcvad")
                        else "energy gate only (no ML VAD)"),
    }


def capabilities(input_name: str = "") -> dict:
    """Describe the real limits of the selected input without guessing."""
    kind = classify_input(input_name)
    virtual = kind == "virtual"
    if kind in ("headset", "array", "usb"):
        echo_risk = "low"
    elif virtual:
        echo_risk = "high"
    else:
        echo_risk = "medium"
    backends = _installed_backends()
    return {
        "input": str(input_name or ""),
        "kind": kind,
        "trusted_for_commands": not virtual,
        "trusted_for_sensitive": not virtual and is_trusted_for_sensitive(input_name),
        "echo_risk": echo_risk,
        "hardware_aec": _aec_hint(input_name),
        **backends,
        # Never true today: real-time vocal/music separation is not implemented.
        "realtime_music_separation": False,
    }


def recommendations(cap: dict) -> list[str]:
    kind = cap.get("kind")
    out: list[str] = []
    if kind == "virtual":
        out.append("The selected input is a virtual/loopback device. Switch to a "
                   "real microphone before giving commands; loopback can contain "
                   "music or another speaker's voice.")
    if cap.get("echo_risk") != "low":
        out.append("Echo risk is not low. Use a headset with a boom microphone and "
                   "route all playback to headphones for reliable commands.")
    if cap.get("hardware_aec") == "none detected":
        out.append("No hardware echo cancellation was detected. Software cannot "
                   "reliably separate a singer or TV from your voice.")
    out.append("Music/vocal separation is not guaranteed with the current hardware. "
               "Pause or lower music for sensitive commands, or use a close-talk mic.")
    return out


def report(cap: dict) -> str:
    """Multi-line honest report for diagnostics."""
    lines = [
        f"Input: {cap.get('input') or '(none selected)'}",
        f"Input type: {cap.get('kind')}",
        f"Echo risk: {cap.get('echo_risk')}",
        f"Hardware echo cancellation: {cap.get('hardware_aec')}",
        f"Software AEC: {cap.get('software_aec')}",
        f"Noise suppression: {cap.get('noise_suppression')}",
        f"Offline source separation: {cap.get('offline_source_separation')}",
        f"Real-time music/vocal separation: "
        f"{'available' if cap.get('realtime_music_separation') else 'not implemented'}",
        "Command trust: " + ("trusted" if cap.get("trusted_for_commands")
                             else "BLOCKED (virtual/loopback input)"),
        "Sensitive-action trust: " + ("trusted" if cap.get("trusted_for_sensitive")
                                      else "not trusted"),
    ]
    return "\n".join(lines)


def short_summary(cap: dict) -> str:
    trust = "trusted" if cap.get("trusted_for_commands") else "virtual input blocked"
    return (f"{cap.get('kind')} input, echo risk {cap.get('echo_risk')}, "
            f"{trust}; real-time music separation not implemented")
