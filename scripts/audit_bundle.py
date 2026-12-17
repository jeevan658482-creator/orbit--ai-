"""Fail packaging on unexpected private data or missing Windows resources."""
from pathlib import Path
import re
import marshal
from PyInstaller.archive.readers import CArchiveReader

root = Path("dist/Orbit")
for name in ("Orbit.exe", "_internal/PySide6/plugins/platforms/qwindows.dll",
             "_internal/ThirdParty.txt", "_internal/Orbit.ico",
             "_internal/LICENSE", "_internal/licenses/python/LICENSE.txt",
             "_internal/playwright/driver/LICENSE",
             "_internal/licenses/LGPL-3.0-only.txt", "_internal/licenses/GPL-3.0-only.txt"):
    if not (root / name).is_file():
        raise SystemExit(f"Missing {name}")
blocked = {".db", ".sqlite", ".sqlite3", ".wav", ".mp3", ".mp4", ".gguf", ".safetensors",
           ".pem", ".key", ".pfx", ".log", ".py", ".jpg", ".webm"}
key = re.compile(rb"(?:sk-(?:proj-)?[a-zA-Z0-9_-]{30,}|AIza[0-9A-Za-z_-]{35}|ghp_[A-Za-z0-9]{36})")
for path in root.rglob("*"):
    if path.is_symlink() or path.is_junction():
        raise SystemExit(f"Unexpected link {path}")
    if not path.is_file():
        continue
    low = path.name.lower()
    if (low in {"qpdf.dll", "qt6pdf.dll", "qtexttospeech_mock.dll", "qt6virtualkeyboard.dll", "ffmpegmediaplugin.dll"}
            or low.startswith(("avcodec-", "avformat-", "avutil-", "swresample-", "swscale-"))
            or path.suffix.lower() in blocked or low.startswith((".env", "settings.json", "orbit.db"))
            or {"screenshots", "recordings", "userdata", ".git", ".venv"} & set(path.parts)
            or key.search(path.read_bytes())):
        raise SystemExit(f"Review unexpected content in {path}")
archive = CArchiveReader(str(root / "Orbit.exe"))
modules = archive.open_embedded_archive("PYZ.pyz")
for module in modules.toc:
    if module.split(".")[0] in {"pytest", "tests", "pip", "mouseinfo", "faster_whisper"}:
        raise SystemExit(f"Unexpected module {module}")
    if key.search(marshal.dumps(modules.extract(module))):
        raise SystemExit(f"Review key pattern in {module}")
if key.search(archive.extract("main")):
    raise SystemExit("Review entry point")
print("Bundle file and key-pattern checks passed")
