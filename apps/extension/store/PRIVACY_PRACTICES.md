# Chrome Web Store — Privacy practices answers (Gravitre)

For the **Privacy** tab when updating the item. Draft until the founder approves the open items at the end.

## Single purpose

Use your Gravitre workspace beside the page you're on: ask questions, decide on proposed actions, and look up the people and companies a page shows.

## Permission justifications

| Permission / host | Justification |
|-------------------|---------------|
| `storage` | Persist the extension's own renewable session + org id after `/extension/connect` |
| `activeTab` | Inject company-site overlay only when the user invokes Enrich |
| `scripting` | Inject overlay UI on allowlisted / active-tab pages |
| `sidePanel` | Side panel with Ask, Approvals and Activity |
| `alarms` | Refresh the pending-approvals count on the toolbar badge once a minute |
| `linkedin.com` / `www.linkedin.com` | Read visible profile context for catalog enrich |
| `mail.google.com` | Read visible message/context for enrich |
| `outlook.office.com` / `outlook.live.com` / `outlook.office365.com` | Same for Outlook web |
| `*.lightning.force.com` / `*.salesforce.com` / `*.force.com` | Salesforce web page context |
| `app.slack.com` | Slack web page context |
| `https://*/*` (optional) | Never asked at install. When the user turns Gravitre on for another site, Chrome asks for that one site only |
| `gravitre.app` / API hosts | Auth handoff + API calls to Gravitre backend |

**Not used:** `debugger`, `<all_urls>`, webRequest blocking, remote code.

## Data use

- **Personally identifiable information:** Yes — page context may include name, email, title, company when visible on the page; sent to Gravitre API for enrich/actions only.
- **Authentication:** Yes — session JWT stored in extension `chrome.storage.local` after connect.
- **Website content:** Yes — visible page fields extracted for enrich; not used to train third-party models outside Gravitre’s product path.
- **Questions and answers:** Yes — what the user types or says in Chat is sent to Gravitre and kept in that conversation.
- **Voice:** only after the user presses the voice button. Chrome's own speech recognition turns speech into text and may send the audio to Google; the extension itself sends Gravitre only the text. Spoken answers come from Gravitre.
- **Remote code:** No.

## Certifications

- [x] I do not sell personal or sensitive user data
- [x] I do not use remote code
- Purpose is limited to the single purpose above

## Privacy policy URL

https://gravitre.app/privacy

## Open before submitting

1. Whether the public privacy policy covers the browser's speech recognition and voice in general. It doesn't today.
2. The statement above about training third-party models needs the answer to O1 in `docs/delivery/FRONT_007_STORE_SUBMISSION_PREP.md`.
3. Every certification is the founder's to make in the dashboard.
