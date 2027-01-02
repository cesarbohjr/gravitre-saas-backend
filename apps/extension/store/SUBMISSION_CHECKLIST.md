# Updating the Chrome Web Store listing

The listing exists: id `mdjhabfjkieockbppehakknkoeoalonj`. **Update it; don't add a new item.** A new one would have no users and a second address.

## Before

1. The website is released first. This version uses addresses the live website may not have.
2. Get the package from the "Client packages (build only)" run (`package-extension`) if there is one on the released commit. Otherwise make it: `python3 scripts/package-extension-chrome-store.py`. The same source always gives the same file; its checksum is in `gravitre-extension-chrome.json`.
3. Its version must be higher than the one in the store. It is **0.8.0**.

## In the dashboard

1. Sign in at https://chrome.google.com/webstore/devconsole with the account that owns the listing. It needs 2-Step Verification.
2. Open Gravitre, then **Package** → **Upload new package**.
3. **Compare the permissions** it shows with the version in the store. Since 0.6.0 no required one was added: 0.7.0 added *optional* access to other sites, asked for one site at a time, and later two test addresses were removed. If the store has a version before 0.6.0, people may be asked to accept new permissions, and Chrome turns the extension off until they do.
4. **Store listing:** copy the text from `LISTING.md`. The name comes from the package and corrects the misspelling.
5. **Privacy:** copy `PRIVACY_PRACTICES.md`. Check the open items at its end first.
6. Replace the screenshots (1280×800): the new Chat, an approval, the page overlay and the business briefing, with sample data only.
7. **Submit for review**, with "publish automatically" off, so you choose the moment.

## After Google accepts

1. Publish. Installed copies update by themselves, usually within a day.
2. Check that **Add to Chrome** on gravitre.app/features/extension opens this listing and shows 0.8.0.
3. Install it fresh in Chrome, Edge and Brave and sign in.

A published version can't be taken back. To return to an earlier one, upload its code under a higher number.
