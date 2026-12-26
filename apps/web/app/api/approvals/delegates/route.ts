import { NextRequest, NextResponse } from "next/server"
import { proxyToFastApi } from "@/lib/backend-proxy"
import { isBackendAvailable } from "@/lib/demo-runtime-fallback"

export async function GET(request: NextRequest) {
  if (isBackendAvailable()) {
    return proxyToFastApi(request, "/api/approvals/delegates")
  }
  return NextResponse.json(
    { delegates: [], detail: "Backend unavailable", error: "FASTAPI_BASE_URL is not configured" },
    { status: 503 },
  )
}
