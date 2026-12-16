# Camera Setup & Vision Guide

Orbit provides permission-controlled camera preview and single-frame capture via `PySide6.QtMultimedia` (`app/sensors/camera.py`).

## Privacy & Hardware Safeguards

- **Camera Permission**: Denied by default (`Capability.CAMERA = denied`).
- **No Silent Activation**: The camera never turns on automatically at startup or in the background.
- **No Continuous Recording**: Single-image capture only; calling `capture_image()` starts, captures one frame, and immediately stops & releases the camera if preview wasn't already open.
- **Visible Red Indicator**: **Pop Agent -> Camera** and **Settings -> Integrations -> Camera** display a red `Cam: ACTIVE` indicator whenever camera hardware is open.
- **Shutdown & Emergency Stop (`Ctrl+Alt+Esc`)**: Both immediately stop and release camera resources.

## Vision Model Requirements

- Captured images stay in memory only and are **never** uploaded to cloud AI providers automatically.
- **Local Vision Models** (e.g., multimodal GGUF/vision models served via LM Studio or Ollama on `127.0.0.1`) keep images local.
- **Cloud Vision Providers** (e.g., OpenAI/Gemini/Claude via BYOK) require explicit `Capability.NETWORK_REQUEST` confirmation per upload and are blocked when **Offline Mode** is enabled.
- If your selected AI model does not support vision, Orbit clearly reports that a vision-capable model must be selected in **Settings -> AI Providers**.
