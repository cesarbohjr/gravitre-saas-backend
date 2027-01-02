import pipeline from "@web/public/illustrations/market-pipeline.svg?url"
import siteHealth from "@web/public/illustrations/market-site-health.svg?url"
import checklist from "@web/public/illustrations/market-compliance.svg?url"
import reports from "@web/public/illustrations/spot-reports.svg?url"
import schedules from "@web/public/illustrations/spot-schedules.svg?url"
import workflows from "@web/public/illustrations/spot-workflows.svg?url"
import hero from "@web/public/illustrations/home-hero.svg?url"
import conversation from "@web/public/illustrations/market-support.svg?url"

// Empty states use object-only scenes so the art stays quiet next to real work; "hero" is the web Home's own.
export const ART = { hero, pipeline, siteHealth, checklist, reports, schedules, workflows, conversation }

const BRIEFING = import.meta.glob<string>(["@web/public/illustrations/briefing-*.svg", "@web/public/illustrations/market-product.svg", "@web/public/illustrations/market-onboarding.svg"], { query: "?url", import: "default", eager: true })
/** The briefing's pictures, kept in the app so they show without the website. */
export const briefingArt = (name: string): string => Object.entries(BRIEFING).find(([path]) => path.endsWith(`/${name}.svg`))?.[1] ?? ""
