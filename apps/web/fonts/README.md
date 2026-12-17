# Gravitre fonts (Nodus full-match)

| Family | Role | Origin |
|--------|------|--------|
| **Inter Display** | Primary UI / marketing (`--font-sans`) | Licensed Nodus Agent Template (Aceternity); TTFs under `inter-display/` |
| **DM Mono** | Mono / labels (`--font-mono`) | Google Fonts via `next/font` |

`vendor/nodus-agent-template/` stays **gitignored**. These files are the committed, license-backed mirror required for design match across web / desktop / extension.

Do not invent alternate brand fonts without Cesar approval.

The current product root layout uses Geist and Geist Mono (Workspace Redesign v4). To retain that typography without build-time internet access, `geist/` vendors the exact Google Fonts upstream variable TTF font blobs (not a different brand or a build-only substitute), with the original SIL Open Font License:

- [Geist variable](https://github.com/google/fonts/blob/main/ofl/geist/Geist%5Bwght%5D.ttf), Git blob `f63f0afc6390323715972b6645115485f37cc9f4`.
- [Geist Mono variable](https://github.com/google/fonts/blob/main/ofl/geistmono/GeistMono%5Bwght%5D.ttf), Git blob `173867dce0580ea751e4b9c558740d34f20ce549`.
- Upstream OFL text (identical in both family directories), Git blob `61f6f4b7853081236aec6407f2dd3c7170997f84`.

`fonts/geist.ts` uses Next.js local font loading in every build, retains the original CSS variables, font families and swap display behavior, and removes Google Fonts egress from the active root layout. Typography changes beyond this dependency recovery still require founder approval.
