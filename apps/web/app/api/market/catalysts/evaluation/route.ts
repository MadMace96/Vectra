import { NextRequest, NextResponse } from "next/server";

export const runtime = "nodejs";

export async function GET(request: NextRequest) {
  const apiUrl = process.env.VECTRA_API_URL;
  if (!apiUrl) return NextResponse.json({ error: "Persistent market analysis is not connected yet." }, { status: 503 });
  const limit = request.nextUrl.searchParams.get("limit") || "500";
  try {
    const response = await fetch(
      apiUrl.replace(/\\/$/, "") + "/api/v1/market/catalysts/evaluation?limit=" + encodeURIComponent(limit),
      { headers: { Accept: "application/json" }, cache: "no-store", signal: AbortSignal.timeout(15000) },
    );
    const result = await response.json();
    return NextResponse.json(result, { status: response.status });
  } catch {
    return NextResponse.json({ error: "Could not connect to MERX catalyst evaluation." }, { status: 502 });
  }
}
