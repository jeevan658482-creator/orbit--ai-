# Orbit & Pop Application Integrations (Phase 6)

Orbit provides a universal, modular `ApplicationConnector` framework (`app/integrations/base.py`) registered in `ConnectorRegistry` and exposed to Pop via `BrokeredToolExecutor` + `PermissionManager`.

## Supported Connectors & Integration Methods

1. **Google Workspace (`app/integrations/google_workspace.py`)**
   - **Services**: Google Drive, Google Docs, Google Sheets, Google Slides, Gmail, Google Calendar.
   - **Method**: Official Google REST APIs + OAuth 2.0 PKCE (`https://accounts.google.com/o/oauth2/v2/auth`).
   - **Security**: Minimum scoped permissions; OAuth client config & tokens saved in Windows Credential Manager; Gmail send, Calendar create, and Drive upload require explicit one-time confirmation; never reads browser cookies or passwords.
   - **Setup**: See [GOOGLE_SETUP.md](GOOGLE_SETUP.md).

2. **Microsoft Office (`app/integrations/microsoft_office.py`)**
   - **Capabilities**: Create, read, and edit `.docx` (Word), `.xlsx` (Excel), and `.pptx` (PowerPoint) files inside allowlisted directories using `python-docx`, `openpyxl`, and `python-pptx`.
   - **Desktop Detection**: Automatically detects Word, Excel, PowerPoint, and COM support via Windows Registry (`winreg`); OpenXML document generation works even when desktop Microsoft Office is not installed.

3. **Web Browsers (`app/integrations/browsers.py`)**
   - **Browsers Detected**: Google Chrome, Microsoft Edge, Brave, Mozilla Firefox.
   - **Method**: Ephemeral isolated Playwright contexts (`BrowserService`); validates HTTP/HTTPS URLs; blocks CAPTCHA/anti-bot/login bypass; downloads only into allowlisted folders; uploads/form submissions require explicit confirmation.
   - **Privacy**: Never reads user browser profiles, saved passwords, cookies, or session tokens.

4. **Development Tools (`app/integrations/dev_tools.py`)**
   - **Tools Detected**: VS Code, Git, GitHub CLI (`gh`), Windows Terminal, Python, Docker, WSL, LM Studio, Ollama.
   - **Safe Actions**: Open authorized project folders, read/edit approved project source files, inspect `git status` / `git diff`, and run strictly allowlisted non-destructive dev commands without shell chaining (`&&`, `;`, `|`). Blocks overwriting `.env` or `.git/` metadata.

5. **Installed Application Discovery (`app/integrations/discovery.py`)**
   - **Manual Refresh**: Scans installed Start Menu shortcuts and visible top-level windows only on explicit user refresh (never scans continuously in the background).
   - **Control**: Users can inspect granted permissions, check connector status (`connected`, `disconnected`, `permission_required`, `not_installed`, `configuration_required`, `unsupported`, `error`), and disable individual connectors in **Settings -> Integrations**.

## Tool Registration & Emergency Stop

All connector actions register in `ToolRegistry` (`app/automation/registry.py`) and pass through `PermissionManager` + `AuditLogger` + `EmergencyStopController` (`Ctrl+Alt+Esc`). Orbit Chat never receives connector execution privileges.
