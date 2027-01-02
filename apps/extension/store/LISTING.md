# Chrome Web Store listing draft (Gravitre extension)

**Status:** PUBLISHED. Public listing for extension id `mdjhabfjkieockbppehakknkoeoalonj` (confirmed 2026-10-21):

`https://chromewebstore.google.com/detail/mdjhabfjkieockbppehakknkoeoalonj`

The store name is misspelled with a double "e". The store takes the name from the uploaded package's `manifest.json`, so the dashboard can't edit it. Fix it by uploading a new package (manifest name "Gravitre", version 0.8.0) and submitting it for review. The old id `iegkidilloajngolbpgfkaeglblnklol` was never live, so don't use it.

This URL is the default in `apps/web/lib/extension-install.ts`. `NEXT_PUBLIC_CHROME_WEB_STORE_URL` on Vercel overrides it. A load-unpacked zip is also published to the rolling GitHub release `extension-latest` by `.github/workflows/extension-release.yml`.

Note: Chrome Web Store **Dev Console** URLs (`chrome.google.com/webstore/devconsole/…`) are not customer install links.

## Listing fields

| Field | Value |
|-------|--------|
| Name | Gravitre |
| Summary | Ask about any page, approve what your agents propose and follow their work, with the same Gravitre workspace. |
| Category | Productivity |
| Language | English |

### Description

Gravitre in your browser, beside the page you're on.

- **Ask** about the page or your business, by typing or by voice, and see which sources an answer used
- **Approve or reject** what your agents propose. Changes to your apps wait for approval unless your workspace's own rules allow them
- **Follow** running work and your business briefing
- **Look up** the person or company on LinkedIn, Gmail, Outlook, Salesforce and Slack; on other sites only after you allow it
- Same account, workspace and permissions as gravitre.app

Needs a Gravitre account. Works in Chrome, Edge and Brave. It doesn't click or type in other websites for you.

### Privacy

Session token and org id stored locally in extension storage. Page context sent to Gravitre API for enrich/actions only. See https://gravitre.app/privacy

## Package

```bash
python scripts/package-extension-chrome-store.py
```

Upload the zip from `apps/extension/dist/gravitre-extension-chrome.zip` in the Chrome Developer Dashboard.

## Screenshots needed (human)

1. Chat in the side panel with an answer and its sources
2. An approval waiting for a decision
3. The overlay on a LinkedIn profile
4. The business briefing

Use sample data, and only what the submitted version does.
