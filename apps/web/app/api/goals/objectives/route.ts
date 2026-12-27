import { NextRequest } from "next/server"
import { proxyToFastApi } from "@/lib/backend-proxy"

// Without this file, `/api/goals/[id]` answers for "objectives" and refuses the POST that saves a measured goal.
export async function POST(request: NextRequest) {
  return proxyToFastApi(request, "/api/goals/objectives")
}
