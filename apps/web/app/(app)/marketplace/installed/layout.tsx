import type { Metadata } from "next"
import { authenticatedMetadata } from "@/lib/authenticated-metadata"

export const metadata: Metadata = authenticatedMetadata(
  "Installed assets | Gravitre",
  "What your team has installed.",
  { canonical: "/marketplace/installed" },
)

export default function Layout({ children }: { children: React.ReactNode }) {
  return children
}
