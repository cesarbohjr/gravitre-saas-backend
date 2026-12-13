import Link from "next/link"
import { MarketingPageHero, MarketingRails } from "@/components/marketing/nodus/page-shell"

/**
 * Account deletion requests (store prep O2, founder decision 2026-12-13). Public, no sign-in, so
 * the stores and people without the app can reach it; the phone and desktop apps link here.
 * The request goes by email, the process the privacy policy already describes. This page makes
 * no promise about timing or retention: those wait on Core's answers (store prep O1).
 */
const DELETION_EMAIL = "privacy@gravitre.app"
const DELETION_MAILTO = `mailto:${DELETION_EMAIL}?subject=${encodeURIComponent("Delete my Gravitre account")}`

export default function DeleteAccountPage() {
  return (
    <div className="bg-[color:var(--g-marketing-canvas)]">
      <MarketingPageHero
        badge="Legal"
        title="Delete your Gravitre account"
        description="You can ask us to delete your Gravitre account and the data associated with it at any time."
        align="left"
      />
      <MarketingRails>
        <div className="mx-auto max-w-3xl space-y-8">
          <section>
            <h2 className="text-xl font-semibold text-charcoal mb-4">How to ask</h2>
            <p className="text-gray-600 mb-4">
              Email <a className="underline underline-offset-2" href={DELETION_MAILTO}>{DELETION_EMAIL}</a> from the
              email address you sign in to Gravitre with, and ask us to delete your account.
            </p>
            <a
              href={DELETION_MAILTO}
              className="inline-flex items-center rounded-md bg-charcoal px-4 py-2 text-sm font-medium text-white"
            >
              Email a deletion request
            </a>
          </section>
          <section>
            <h2 className="text-xl font-semibold text-charcoal mb-4">Signing out is not deleting</h2>
            <p className="text-gray-600">
              Signing out of the Gravitre phone or desktop app, or uninstalling it, doesn&apos;t delete your account.
            </p>
          </section>
          <section>
            <h2 className="text-xl font-semibold text-charcoal mb-4">More about your data</h2>
            <p className="text-gray-600">
              Our <Link className="underline underline-offset-2" href="/privacy">Privacy Policy</Link> explains what we
              collect and how we use it.
            </p>
          </section>
        </div>
      </MarketingRails>
    </div>
  )
}
