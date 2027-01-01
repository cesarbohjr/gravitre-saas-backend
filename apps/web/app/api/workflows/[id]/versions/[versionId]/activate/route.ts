import { NextRequest } from "next/server"
import { proxyToFastApi } from "@/lib/backend-proxy"

export async function POST(request: NextRequest, { params }: { params: Promise<{ id: string; versionId: string }> }) {
  const { id, versionId } = await params
  return proxyToFastApi(request, `/api/workflows/${encodeURIComponent(id)}/versions/${encodeURIComponent(versionId)}/activate`)
}
