# Orbit UI, Shortcuts & Resource Design Specification

*Implemented through Phase 8 (UI refinement and desktop shortcut improvements).*

## Design Language (Lemon AI-Inspired)

- **Compact Floating Popup**: Minimalist, distraction-free floating surface with smooth rounded corners, crisp modern typography, and restrained controls.
- **Unified Modes**: Orbit Chat (`Alt + Space`) and Pop Agent (`Alt + Shift + Space`) share the same light/dark theme tokens and clean surface language.
- **Fast & Lightweight**: Quick open/close transitions, `Escape` to hide, optional always-on-top pin, responsive resizing, system tray icon, and optional floating desktop dot.
- **Floating Dot**: Clamped to available screen bounds; click opens Chat, double-click opens Pop, and its context menu includes Settings, hide, and Emergency Stop. Theme colors, hover feedback, and idle/active/danger status styling are supported.
- **Quick Search**: `Ctrl + K` opens Universal Search while Orbit Chat is focused.
- **No Clutter**: Avoid heavy gradients, decorative dashboards, or continuous background animations.

## Mode-Specific Surfaces

- **Orbit Chat (`Alt + Space`)**: Message stream, prompt composer, file/image attachment picker, optional screen-understanding consent button, voice input trigger, model selector, and conversation history drawer.
- **Pop Agent (`Alt + Shift + Space`)**: Active task summary, current step/action badge, execution progress bar, prominent **Pause / Resume / Stop** controls, inline trusted **Permission Request** card (showing `ActionPreview`), expandable activity log, and visible camera/microphone active indicators whenever sensors are in session.

## Global Shortcuts & Windows Constraints

- Default shortcuts: `Alt + Space` (Orbit Chat), `Alt + Shift + Space` (Pop Agent), plus an independent Emergency Stop shortcut.
- All shortcuts are user-customizable and validated against existing Windows hotkey conflicts before registration.
- Dragged floating interfaces remain within the active screen's available work area.
- Resource target: Windows 10/11 (PC only), smooth on 16 GB RAM and integrated graphics, low idle CPU, fast startup, no administrator privileges by default.
