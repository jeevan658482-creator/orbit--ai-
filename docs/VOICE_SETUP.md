# Voice Setup Guide (Microphone, Speech-to-Text & Offline TTS)

Orbit supports push-to-talk voice input (`app/sensors/audio.py`, `app/sensors/speech.py`) and offline native Windows speech output (`app/sensors/tts.py`).

## Security & Privacy Defaults

- **Microphone Permission**: Denied by default (`Capability.MICROPHONE = denied`).
- **Push-to-Talk Only**: Continuous listening is disabled; audio is captured only after clicking **Mic** (Orbit Chat) or **Voice** (Pop Agent).
- **Visible Indicator**: Both windows and **Settings -> Integrations -> Microphone & Voice** show a red **RECORDING LIVE** badge and live audio level meter whenever the mic stream is open.
- **Emergency Stop (`Ctrl+Alt+Esc`)**: Immediately halts recording and releases audio hardware.

## Speech-to-Text (STT) Options

Configured in **Settings -> Integrations -> Microphone & Voice**:

1. **Local Whisper HTTP Endpoint (Default)**: `http://127.0.0.1:8000/v1/audio/transcriptions` (compatible with local Whisper servers such as `faster-whisper-server` or `whisper.cpp` server). Stays completely offline on localhost.
2. **Local `faster-whisper` (Optional)**: If you manually install `faster-whisper` into `.venv` and point **Local Model Path** to a local CTranslate2 Whisper directory, Orbit runs offline transcription locally. Orbit never downloads large speech models automatically.
3. **BYOK Cloud Whisper API (Optional)**: Uses your saved OpenAI-compatible provider key in Windows Credential Manager and prompts explicitly via `Capability.NETWORK_REQUEST` before uploading any audio clip; blocked automatically when **Offline Mode** is enabled.

## Offline Text-to-Speech (TTS)

- Uses `PySide6.QtTextToSpeech` backed by native Windows SAPI voices—works 100% offline with zero cloud calls.
- Text output remains the default; click **Speak** / **Stop Voice** in Orbit Chat or enable **Auto-Speak** in **Settings -> Integrations -> Microphone & Voice** and adjust voice, rate, and volume.
