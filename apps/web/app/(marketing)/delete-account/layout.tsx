import { marketingMetadata } from "@/lib/seo"

export const metadata = marketingMetadata({
  canonical: "/delete-account",
  title: "Delete your Gravitre account",
  description: "How to ask Gravitre to delete your account and the data associated with it.",
})

export default function DeleteAccountLayout({ children }: { children: React.ReactNode }) {
  return children
}
