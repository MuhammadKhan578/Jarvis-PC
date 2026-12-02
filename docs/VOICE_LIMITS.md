# Voice, microphones and music: what is real

This page records the honest state of the voice stack on this PC. It is written
so nobody can mistake a best-effort feature for a guarantee.

## What exists

- `Hey JARVIS` wake matching with many misheard variants.
- An active session that does not need the wake word again, closed after
  3 minutes with no command so a TV or a lyric cannot keep issuing commands.
- `Ctrl+Alt+J` push-to-talk/wake fallback.
- `Ctrl+Alt+S` emergency stop for speech and tool actions.
- An energy-gate "VAD" with an adaptive noise floor and microphone boost.
- Optional local MFCC speaker-similarity lock (13 values, cosine `0.80`).
- TTS fallback: Edge TTS, then Google fallback, then Windows SAPI.
- Local natural-language clean-up added in this round: hesitation and
  politeness removal, repeated-word collapse, common misheard wake words,
  a few Roman-Urdu spellings, correction markers (`no`, `nahi`, `matlab`,
  `I mean`) and incomplete-sentence detection.
- An honest audio capability report (`jarvis_core/audio_frontend.py`) and a
  diagnostics row that names the input type, echo risk, installed audio
  backends, and whether real-time music/vocal separation exists.

## What does not exist (do not claim it)

- No acoustic echo cancellation.
- No noise suppression beyond level gating and gain.
- No music/speech source separation.
- No real singer-versus-user classifier.
- No voice barge-in while Jarvis is speaking. Audio during TTS is discarded;
  the working interruption path is the `Ctrl+Alt+S` hotkey.
- No local wake-word detector. The wake word is checked **after** cloud speech
  recognition, so room audio is sent to Google even while Jarvis is "asleep".
- No speech-confidence score. The recognizer returns text only; any non-empty
  text is accepted after the optional speaker lock.
- The MFCC voice lock is a convenience similarity check, not biometric
  security. It covers only the PC microphone path; typed input, hotkeys, phone,
  Asterisk and Device Link bypass it.

## The mandatory music-through-speakers scenario

Setup: music or a video plays through the PC speakers while the user talks to
Jarvis.

What is guaranteed today: **nothing about separation.** On this PC the default
input is a virtual `CABLE Output`, not a physical microphone, and the machine
has no dedicated microphone array with hardware echo cancellation.

Consequences:

1. If the selected input is a virtual/loopback device, the report marks it
   `BLOCKED` for command trust, the HUD labels it `[VIRTUAL - NOT TRUSTED]`, and
   the microphone startup log warns that system audio may be captured.
2. If a real microphone is selected, its echo risk depends on the device. A
   headset or close-talk microphone is `low`; a laptop microphone with speakers
   is not.
3. A singer, TV or video can still be recognized as a command. The energy gate
   cannot tell music with vocals from speech, and the wake word is checked after
   transcription. This is not fixed by the new clean-up layer.
4. During Jarvis's own TTS, the microphone input is discarded. That prevents
   self-echo, but it also means the user cannot interrupt by voice.

The honest result: **with speakers and a laptop microphone, Jarvis cannot
reliably distinguish the user from a singer or TV.** A close-talk headset plus
headphones is the practical fix. A USB speakerphone or beamforming array with
real hardware AEC is the fix if speakers must stay in the room.

## Recommended operating rules

- Route all playback (Jarvis TTS, music, video, games) to headphones.
- Use a headset boom microphone and select it explicitly in the HUD.
- Use push-to-talk (`Ctrl+Alt+J`) around media instead of leaving Jarvis awake.
- Say `go to sleep` after an exchange, or use the HUD standby toggle.
- Pause or lower music for sensitive commands.
- Treat the voice lock as optional. Re-enroll with the same microphone used for
  commands, in the real room. Turn it off if it rejects the real user or accepts
  other people.

## Privacy

The stored voiceprint vector is local and never uploaded. The **speech clip is
uploaded to Google's free Web Speech endpoint** for transcription, including
phrases heard while Jarvis is asleep. Do not describe the voice feature as
"no audio leaves the PC".

## What would be needed for a real upgrade

- A local VAD/keyword spotter so the PC does not upload every room sound.
- WebRTC/Speex AEC with a loopback reference of system output.
- RNNoise/DeepFilterNet-style noise suppression.
- A neural speaker embedding with multi-sample enrollment and calibrated
  thresholds, not one mean MFCC vector.
- A conversation/turn-taking timeout and confidence-gated execution.
- Real barge-in with an echo-tail guard, tested on the actual microphone.

None of these are claimed as done. The current release only reports the limits
and prevents a virtual cable from being silently treated as a trusted
microphone.
