import { notFound } from "next/navigation"

import { AccountRequestHarness } from "./harness"

/** Mock-only account deletion request states. 404 unless the Playwright harness flag is set. */
export default async function AccountRequestE2EPage() {
  if (process.env.NEXT_PUBLIC_PLAYWRIGHT_E2E !== "1" && process.env.PLAYWRIGHT_E2E !== "1") {
    notFound()
  }
  return <AccountRequestHarness />
}
