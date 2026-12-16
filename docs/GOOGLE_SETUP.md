# Google Workspace Setup Guide (Official OAuth 2.0 PKCE)

Orbit connects to Google Drive, Docs, Sheets, Slides, Gmail, and Calendar **only** when you explicitly configure your own Google Cloud Desktop OAuth Client ID and sign in with OAuth 2.0 consent.

> Orbit never extracts Chrome/Edge/Firefox cookies, passwords, or browser sessions, and includes zero embedded Google OAuth secrets.

## Step 1: Create a Google Cloud Project & Desktop OAuth Client

1. Open [Google Cloud Console](https://console.cloud.google.com/) and create or select a project.
2. Enable only the APIs you plan to use:
   - Google Drive API
   - Google Docs API
   - Google Sheets API
   - Google Slides API
   - Gmail API
   - Google Calendar API
3. Go to **APIs & Services -> OAuth consent screen**:
   - Choose **External** (or Internal for Google Workspace orgs) and add yourself as a **Test User**.
   - Select only the minimum scopes needed (`drive.file`, `documents`, `spreadsheets`, `presentations`, `gmail.readonly`, `gmail.compose`, `calendar.events`).
4. Go to **APIs & Services -> Credentials -> Create Credentials -> OAuth client ID**:
   - Application type: **Desktop app**
   - Copy the **Client ID** (and optional **Client Secret**).

## Step 2: Configure in Orbit Settings

1. Open **Orbit Settings -> Integrations -> Google Workspace**.
2. Paste your **OAuth Client ID** (and optional Client Secret) and keep Redirect URI `http://127.0.0.1:8769/callback`.
3. Click **Save OAuth Config** (stored securely in Windows Credential Manager).
4. Click **Generate OAuth URL**, open the URL in your browser, approve consent, copy the `code` query parameter from the redirect URL, paste it into **Auth Code**, and click **Connect Account**.
5. Grant **External Integrations** and **Network Request** permissions in **Settings -> Permissions** (denied by default). Sending Gmail, creating Calendar events, or uploading Drive files still prompts for fresh explicit confirmation every time.
6. Click **Disconnect** at any time to delete stored OAuth tokens.
