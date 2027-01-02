# Getting Gravitre's apps to customers: founder checklist

Prepared 2027-01-02. One list for the desktop, phone, Chrome and car versions. Nothing here has been bought, submitted, signed or published, and each of those needs the founder's approval first. Phone store answers in detail: `FRONT_007_STORE_SUBMISSION_PREP.md`. Chrome listing text: `apps/extension/store/`.

Four separate statuses, never one: **built**, **handed over**, **checked on real devices after launch**, **approved by a store**.

## Where each app stands

| App | Version in the source | What customers can get today | Built from `development` | Still needed |
|---|---|---|---|---|
| Windows, Mac, Linux | 0.5.0 | 0.4.1, unsigned (GitHub release, 2026-10-30) | Each run of "Client packages (build only)" | Signing for Windows and Mac, a release, a check on a real computer of each kind |
| Android | 0.1.0 | Nothing | Same run, unsigned | Play account, upload key, internal test on a phone |
| iPhone | 0.1.0 | Nothing | Same run, simulator only | Apple account, signing, TestFlight on a phone |
| Chrome, Edge, Brave | 0.8.0 | An older version in the Chrome Web Store, plus a zip on GitHub | Same run, and repeatable: the same source gives the same file | Upload to the existing listing, review by Google |
| CarPlay | Not built | Nothing | No | Apple's permission first, then the build |
| Android Auto | Not built | Nothing | No | No fitting category today; see below |

The numbers were raised because 0.4.1 (desktop) is already published and 0.7.1 (Chrome) is already the GitHub zip; releasing today's source under the same number would publish nothing new. The build run keeps every package for 30 days with one list of checksums (`packages.json`, `SHA256SUMS`) naming the exact commit.

## What only the founder can do

Start with 1 and 2: everything else waits on them.

| # | Step | Cost | How long | Notes |
|---|---|---|---|---|
| 1 | Confirm the company's legal name, address, website and a work email on that domain | – | – | Apple and Google compare these with D&B's record. They must match exactly |
| 2 | Look up or request the company's D-U-N-S number at Dun & Bradstreet | Free. Ignore paid "fast" services | Apple says up to 5 business days plus 2; Google says up to 30 days | Needed for a company account with both |
| 3 | Join the Apple Developer Program as a company, with two-step sign-in on | $99 a year | After step 2 | You must be able to sign for the company. Covers iPhone, TestFlight and signing the Mac app |
| 4 | Open a Google Play Console company account | $25 once | After step 2 | Name and address must match the payments profile |
| 5 | Choose how Windows is signed | See below | Days to weeks | Check eligibility before paying |
| 6 | Sign in to the Chrome Web Store dashboard with the account that owns the current listing | Already paid, if that account still works | – | Same listing, not a new one |
| 7 | Decide whether to ask Apple for CarPlay | Free to ask | Apple doesn't say | The request form is behind your Apple sign-in |

Store keys and passwords as GitHub Actions secrets or in a password manager. Never send them in chat, email or an issue. Losing the Play upload key can be repaired with Google; a lost key for app updates on the desktop can't, so keep two copies.

## Signing: the choices

| | What it gives | Cost | Watch for |
|---|---|---|---|
| **Mac:** Developer ID and Apple's check ("notarization") | Opens without a warning, downloaded from gravitre.app | In the $99 a year | Recommended. The Mac App Store isn't needed and would limit the shortcut and tray |
| **Windows:** Microsoft Artifact Signing | Signed in the build, no USB key | $9.99 a month for up to 5,000 signatures | **Ask Microsoft first.** Answers on its own forum say a company needs about three years of verifiable history, and differ on which countries count. Billing starts when the account is created |
| **Windows:** certificate from a certificate company | Works for newer companies | Get two quotes; not verified here | The key lives on a USB device or in the seller's cloud; choose the cloud kind, so the build can use it |
| **Windows:** Microsoft Store | The store signs it | Check the current fee | A second place to update. Needs its own package work, not done |
| **Linux** | Checksums | Free | No signing authority exists for these. The AppImage, .deb and .rpm are for 64-bit Intel/AMD computers only |

Recommended: Apple for the Mac, and Microsoft Artifact Signing if the company qualifies, otherwise a cloud-held certificate. Until then the downloads stay marked unsigned, and the download page already explains the warnings.

A signed app doesn't yet update itself: it tells people a new version is out and opens the download page. Self-updating needs one more key and is not built.

## Releasing, in order, once approved

1. **Website first**, because the new Chrome version uses addresses the live website doesn't have yet.
2. **Desktop.** **Any merge to `main` that touches the desktop app publishes 0.5.0 by itself once all four builds pass, signed or not.** So signing comes first: you add the secrets named in `docs/desktop/SIGNING_AND_LATENCY.md`, and an engineer connects them in `.github/workflows/desktop-tauri.yml` and the Windows settings, which isn't done. The download page offers the new version as soon as it is published. Then update `apps/web/public/desktop/latest.json` to 0.5.0, with `signed` true only if it is. Installed apps read that file to learn about a new version, so they say nothing until it changes.
3. **Chrome.** Steps in `apps/extension/store/SUBMISSION_CHECKLIST.md`.
4. **Android.** Upload the signed bundle to Play's internal test, install it from there on a phone, then ask for review. Turn on Play App Signing.
5. **iPhone.** On a Mac, make the project with `pnpm ios:init` in `apps/mobile`, which puts Gravitre's icons in. Upload to TestFlight, test on a phone, then ask for review.

To go back: for the desktop, turn the bad release on GitHub back into a draft, which takes it off the download page, and set `latest.json` to the earlier version, which stops the notice in installed apps. Then raise the version number before the next desktop merge, or the same bad number is published again and people who have it aren't told. Chrome and both phone stores can't return to an old file; upload the old code under a higher number.

## Checks on real devices, after release

None of these has been done. Each needs a real computer or phone.

- [ ] Install, sign in, ask a question, approve something, close, reopen still signed in, update, uninstall: on Windows, a Mac (each chip), and Linux
- [ ] The same on an iPhone and an Android phone, with the microphone and Face ID or fingerprint prompts
- [ ] Sign out on one device, and remove a person from a workspace: the others stop showing its content
- [ ] The Chrome version on Gmail, Outlook, LinkedIn, Salesforce and Slack, in Chrome, Edge and Brave
- [ ] gravitre.app's download and Chrome links lead to the released versions
- [ ] Interrupting Gravitre while it speaks takes 300 ms or less (still NOT PASSED on a device)

## Cars

- **CarPlay.** Apple lists voice-based conversational apps among its CarPlay kinds. Gravitre needs Apple's permission before a build can run in a car. A draft request is in `FRONT_007_STORE_SUBMISSION_PREP.md`, section 6. The exact permission name and oldest supported iPhone version could not be read from Apple's pages here and must be checked first.
- **Android Auto.** Google's list has media, messaging, calling, navigation, points of interest, connected devices, weather and parked apps. **None is for talking to an assistant**, so Gravitre shouldn't be submitted as one of them. Driving mode on the phone itself, over the car's Bluetooth, is the route there.

## Open before any store submission

1. **Privacy answers.** How long voice recordings and transcripts are kept, who processes them, and whether anything trains a model (O1 and O3 in the store document).
2. **Chrome's voice button uses Chrome's own speech recognition**, which can send audio to Google. The privacy answers now say so; the public policy doesn't.
3. **Deleting an account** still goes by email. Both phone stores ask for a way to start it in the app (O2).
4. **A demo account** with sample work for the reviewers.
5. **Screenshots** of the new Chat for each store.

Sources: [Apple enrollment](https://developer.apple.com/help/account/membership/program-enrollment/), [Apple memberships](https://developer.apple.com/support/compare-memberships), [Google Play account](https://support.google.com/googleplay/android-developer/answer/13628312), [Microsoft Artifact Signing](https://azure.microsoft.com/en-us/products/artifact-signing), [a Microsoft forum answer on eligibility](https://learn.microsoft.com/en-us/answers/questions/5977141/azure-artifact-signing-trusted-signing-is-a-us-llc), [Chrome permission warnings](https://developer.chrome.com/docs/extensions/develop/concepts/permission-warnings), [CarPlay](https://developer.apple.com/carplay/), [Android for Cars](https://developer.android.com/training/cars). Microsoft's and Chrome's pages were read through search results only; check prices before paying.
