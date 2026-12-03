"""Small, deterministic language clean-up for commands.

This module does not replace Gemini.  It only removes noise that speech
recognition and natural speech add around a command, and it reports whether a
sentence is too vague or unfinished to act on.  Open-ended reasoning still goes
to Gemini unchanged.

The functions are deliberately conservative:

* hesitations ("umm", "uh") and politeness ("please") are removed;
* known misheard wake words and a few Roman-Urdu spellings are repaired;
* repeated command words ("open open chrome") are collapsed;
* a correction marker ("no", "nahi", "matlab", "I mean") replaces the earlier
  command instead of appending to it;
* a bare "no", "acha", "ok" or "stop" is never silently deleted, because it can
  be a real answer to a question.
"""
from __future__ import annotations

import difflib
import re
from dataclasses import asdict, dataclass

# Pure hesitation sounds are safe to remove anywhere.
_HESITATION = {
    "umm", "um", "uh", "uhh", "uhm", "er", "erm", "ah", "ahh", "eh",
    "hmm", "hm", "mmm", "mmmh", "please", "plz", "pls",
}

# Discourse markers are only removed from the front, and only when a real
# command follows.  On their own they are answers ("acha" = okay).
_LEADING_DISCOURSE = {"acha", "achha", "accha", "yar", "yaar", "yarr", "matlab"}

# Whole-token repairs.  Keys are lowercase.
_SPEECH_FIXES = {
    "jervis": "jarvis", "jarvas": "jarvis", "jarvish": "jarvis",
    "jarwis": "jarvis", "jervas": "jarvis", "jarves": "jarvis",
    "gharvis": "jarvis",
}
# "travis" is deliberately NOT repaired: "play Travis Scott" is a real music
# request and must not turn into "play Jarvis Scott".
_ROMAN_FIXES = {
    "kro": "karo", "krdo": "kar do", "krdn": "kar dein",
    "bnd": "band", "chlao": "chalao", "chala": "chalao",
    "btao": "batao", "btado": "bata do",
    "krna": "karna", "waps": "wapas",
}

# Duplicate collapse is limited to words where a repeat is almost always an
# STT stutter, not intentional emphasis ("very very good" is left alone).
_DEDUPE = {
    "open", "close", "start", "stop", "play", "pause", "search", "show",
    "send", "call", "no", "nahi", "please", "karo", "chalao", "band",
}

# A correction marker at the start replaces the previous pending command.
_CORRECTION_MARKERS = (
    "i mean", "i meant", "matlab", "nahi", "nahin", "no", "sorry",
    "actually", "instead", "rather", "balke", "balki",
)

# Pronouns and bare verbs that carry no task by themselves.
_GENERIC = {
    "it", "this", "that", "isko", "isay", "ise", "usko", "usay", "wo",
    "ye", "yeh", "yahan", "wahan", "same", "again", "dobara", "phir",
    "karo", "kar", "kardo", "do", "continue", "jari",
}

# Sentences ending on these words are usually unfinished.
_TRAILING_CONNECTORS = {
    "and", "aur", "then", "phir", "with", "ke", "ka", "ki", "ko", "se",
    "mein", "me", "or", "to", "par", "but", "lekin", "ya",
}

_URDU_RE = re.compile(r"[\u0600-\u06ff]")


def _clean_spacing(text: str) -> str:
    text = str(text or "").replace("\u2026", " ")
    # Keep letters/digits, Urdu letters, apostrophes inside words, and spaces.
    text = re.sub(r"[^\w'\s]", " ", text, flags=re.UNICODE)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _match_case(original: str, replacement: str) -> str:
    if original[:1].isupper():
        return replacement.capitalize()
    return replacement


def normalize(text: str) -> str:
    """Remove hesitations, repair known tokens, and collapse STT stutters."""
    cleaned = _clean_spacing(text)
    if not cleaned:
        return ""
    out: list[str] = []
    for token in cleaned.split(" "):
        core = token.strip("'")
        low = core.lower()
        if low in _HESITATION:
            continue
        fixed = _SPEECH_FIXES.get(low)
        if fixed:
            out.append(_match_case(token, fixed))
            continue
        roman = _ROMAN_FIXES.get(low)
        if roman:
            out.extend(_match_case(token, part) for part in roman.split(" "))
            continue
        out.append(token)
    final: list[str] = []
    for token in out:
        low = token.strip("'").lower()
        if final and low in _DEDUPE and final[-1].strip("'").lower() == low:
            continue
        final.append(token)
    return " ".join(final).strip()


def strip_leading_discourse(text: str) -> str:
    """Drop 'acha/yar/matlab' only when a real command follows."""
    tokens = text.split()
    while len(tokens) > 1 and tokens[0].strip("'").lower() in _LEADING_DISCOURSE:
        tokens.pop(0)
    return " ".join(tokens)


def correction(text: str) -> tuple[bool, str]:
    """Return ``(is_correction, replacement_command)``.

    ``no, open chrome`` -> ``(True, "open chrome")``
    ``no``             -> ``(True, "")``
    ``open chrome``    -> ``(False, "open chrome")``
    """
    current = normalize(text)
    is_correction = False
    while current:
        low = current.lower()
        marker = next((m for m in _CORRECTION_MARKERS
                       if low == m or low.startswith(m + " ")), "")
        if not marker:
            break
        is_correction = True
        current = strip_leading_discourse(
            current[len(marker):].strip(" ,"))
    return is_correction, strip_leading_discourse(current)


def is_incomplete(text: str) -> bool:
    """True when the sentence stops on a connector or an ellipsis."""
    raw = str(text or "").strip()
    if raw.endswith(("...", "\u2026")):
        return True
    cleaned = normalize(text)
    if not cleaned:
        return False
    return cleaned.split(" ")[-1].strip("'").lower() in _TRAILING_CONNECTORS


def is_urdu_script(text: str) -> bool:
    return bool(_URDU_RE.search(str(text or "")))


def is_generic(text: str) -> bool:
    """True when the whole command is only a pronoun / 'do it'."""
    tokens = normalize(text).lower().split()
    if not tokens:
        return True
    return all(t in _GENERIC for t in tokens)


@dataclass(frozen=True)
class Understanding:
    raw: str
    normalized: str
    command: str
    correction: bool
    incomplete: bool
    ambiguity: str  # "clear" | "clarify" | "empty"
    reason: str

    def needs_clarification(self) -> bool:
        return self.ambiguity == "clarify"

    def as_dict(self) -> dict:
        return asdict(self)


def analyze(text: str) -> Understanding:
    """Classify a sentence for local handling without inventing an intent."""
    raw = str(text or "").strip()
    normalized = strip_leading_discourse(normalize(raw))
    was_correction, command = correction(raw)
    command = strip_leading_discourse(command)
    incomplete = is_incomplete(raw)

    if was_correction and not command:
        # "no" / "matlab" on their own: the user started a correction but did
        # not say what to do instead, so ask rather than ignoring it.
        return Understanding(raw, normalized, command, True, incomplete,
                            "clarify", "correction without a replacement")
    if not normalized or not command:
        return Understanding(raw, normalized, command, was_correction,
                            incomplete, "empty", "no command words")
    if was_correction:
        reason = "replaces the previous command"
    elif (len(command.split()) == 1
          and command.strip("'").lower() in _LEADING_DISCOURSE):
        return Understanding(raw, normalized, command, False, incomplete,
                            "clarify", "the sentence only contains a filler word")
    elif is_generic(command):
        return Understanding(raw, normalized, command, False, incomplete,
                            "clarify", "the command is only a pronoun or 'do it'")
    elif incomplete:
        return Understanding(raw, normalized, command, False, True,
                            "clarify", "the sentence stops before the task is finished")
    else:
        reason = "clear"
    return Understanding(raw, normalized, command, was_correction,
                        incomplete, "clear", reason)


_ANSWER_WORDS = {
    "yes", "yeah", "yep", "no", "nope", "ok", "okay", "sure", "fine",
    "acha", "achha", "accha", "haan", "han", "nahi", "na", "stop",
    "cancel", "ruko", "chup",
}


# ---------------------------------------------------------------------------
# Wake word
# ---------------------------------------------------------------------------
WAKE_WORDS = {
    "jarvis", "jarvas", "jervis", "jarvish", "jarwis", "harvis", "garvis",
    "charvis", "jarves", "jarvi", "jervas", "gharvis", "jarviss",
}

# "Travis" is a real name and a real artist.  It is accepted only as
# "hey travis" / "hi travis" (a common misheard "hey jarvis"), never as a
# standalone wake word.  It is also never rewritten in the transcript.
_AMBIGUOUS_NAMES = {"travis"}
_WAKE_PREFIXES = {"hey", "hi", "ok", "okay", "yo", "hello"}


def find_wake(text: str):
    """Return the wake word heard (one token or two like 'jar vis'), else None."""
    words = re.findall(r"[a-z]+", (text or "").lower())
    for i, w in enumerate(words):
        if w in _AMBIGUOUS_NAMES:
            if i and words[i - 1] in _WAKE_PREFIXES:
                return w
            continue
        if w in WAKE_WORDS or (
                len(w) >= 5 and difflib.SequenceMatcher(None, w, "jarvis").ratio() >= 0.72):
            return w
    for a, b in zip(words, words[1:]):
        joined = a + b
        if joined in _AMBIGUOUS_NAMES:
            continue
        if joined in WAKE_WORDS or (
                len(joined) >= 5
                and difflib.SequenceMatcher(None, joined, "jarvis").ratio() >= 0.8):
            return a + " " + b
    return None


def strip_wake(text: str, hit: str) -> str:
    """Remove one wake-word hit and any greeting left in front of it."""
    pat = r"\b" + r"\s+".join(re.escape(p) for p in str(hit).split()) + r"\b"
    t = re.sub(pat, " ", text or "", count=1).strip()
    t = re.sub(r"^(?:hey|hi|ok|okay|hello)\b", "", t, flags=re.I).strip()
    return re.sub(r"\s+", " ", t)


def normalize_for_speech(text: str) -> str:
    """Normalisation used on a fresh speech-recognition transcript.

    It removes noise, repairs known STT words, and applies a correction marker
    ("no, open chrome" -> "open chrome").  It never deletes a lone answer word:
    a bare "no" or "yes" is kept, and pure noise becomes an empty string so it
    is never queued as a command.
    """
    cleaned = strip_leading_discourse(normalize(text))
    if cleaned:
        was_correction, replacement = correction(cleaned)
        if was_correction and replacement:
            return replacement
        if (len(cleaned.split()) == 1
                and cleaned.strip("'").lower() in _LEADING_DISCOURSE
                and cleaned.strip("'").lower() not in _ANSWER_WORDS):
            return ""
        return cleaned
    raw = _clean_spacing(text)
    if raw.strip("'").lower() in _ANSWER_WORDS:
        return raw
    return ""
