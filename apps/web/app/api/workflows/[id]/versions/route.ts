import { NextRequest } from "next/server"
import { proxyToFastApi } from "@/lib/backend-proxy"

// Every saved version, newest first, and which one is published.
export async function GET(request: NextRequest, { params }: { params: Promise<{ id: string }> }) {
  const { id } = await params
  return proxyToFastApi(request, `/api/workflows/${encodeURIComponent(id)}/versions`)
}
