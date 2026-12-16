# Website & Cloudflare Workers Static Assets Deployment

The Orbit website in `website/` is pure static HTML, CSS, and JavaScript configured via `wrangler.jsonc` for **Cloudflare Workers Static Assets** (`assets.directory = "./website"`).

## Cost & Hosting Model

- **Target infrastructure cost**: INR 0 (Cloudflare free tier + GitHub free hosting).
- **No fake downloads**: Until a tested Windows installer is built in Phase 9, download buttons must display **Coming Soon**.

## Local Preview (No External Network Required)

From the `Orbit` directory, run Python's built-in HTTP server:

```powershell
.venv\Scripts\python.exe -m http.server 8080 --directory website
```

Then open `http://localhost:8080` in your browser.

## Future Git-Based Cloudflare Deployment (When Approved)

When ready to publish:

1. Connect the GitHub repository (`https://github.com/jeevan658482-creator/orbit--ai-`) in the Cloudflare dashboard (**Workers & Pages** -> **Create** -> **Import a repository**), or deploy via Wrangler CLI when authorized:
   - Build command: *(none required — static assets)*
   - Deploy command: `npx wrangler deploy`
2. Cloudflare reads `wrangler.jsonc` and serves `./website` directly from edge static assets with custom `404.html` handling.

*Phase 8 updated the local `website/` source only. No Cloudflare settings, deployment configuration, or live deployment were changed. Do not deploy the site as a release announcement until Phase 10 release approval.*
