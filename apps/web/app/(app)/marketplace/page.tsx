import { redirect } from "next/navigation"

/** The catalog lives at /marketplace/assets; blog posts and older links still point here. */
export default function MarketplacePage() {
  redirect("/marketplace/assets")
}
