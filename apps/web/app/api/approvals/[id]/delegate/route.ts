import { NextRequest, NextResponse } from "next/server"
import { proxyToFastApi } from "@/lib/backend-proxy"
import { isBackendAvailable } from "@/lib/demo-runtime-fallback"

interface RouteParams {
  params: Promise<{ id: string }>
}

export async function POST(request: NextRequest, { params }: RouteParams) {
  const { id } = await params
  if (isBackendAvailable()) {
    return proxyToFastApi(request, `/api/approvals/${encodeURIComponent(id)}/delegate`)
  }
  return NextResponse.json(
    { detail: "Backend unavailable", error: "FASTAPI_BASE_URL is not configured" },
    { status: 503 },
  )
}
