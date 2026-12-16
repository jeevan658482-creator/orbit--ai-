# Orbit website deployment

The existing GitHub integration targets Cloudflare Workers Static Assets under **orbit--ai**. Use the existing Worker only. Wrangler serves `./website` and its 404 page. Keep `SKIP_DEPENDENCY_INSTALL=true` in the Cloudflare build environment. No compilation or Windows Python packages are needed. This repository cannot confirm dashboard settings by itself.

Preview locally from the repository root with `.venv\Scripts\python.exe -m http.server 8080 --bind 127.0.0.1 --directory website`. Test both themes, both screenshots, keyboard navigation, FAQ and mobile widths.

After pushing main, confirm the commit and result in the existing Worker's deployment history. Verify the published URL, navigation and Coming soon state. Do not infer a workers.dev subdomain from the repository name. Keep downloads disabled until a verified public pre-release exists and its anonymous downloads match the published manifest.
