import { NextRequest } from "next/server"
import { proxyToFastApi } from "@/lib/backend-proxy"

// What an action takes, and the fields it can set in the connected app, custom fields included.
export async function GET(request: NextRequest, { params }: { params: Promise<{ action: string }> }) {
  const { action } = await params
  return proxyToFastApi(request, `/api/connectors/catalog/fields/${encodeURIComponent(action)}${request.nextUrl.search}`)
}
