import { NextRequest, NextResponse } from "next/server";

export const runtime = "nodejs";

export async function GET(request: NextRequest) {
  const apiUrl = process.env.VECTRA_API_URL;
  const token = process.env.VECTRA_API_TOKEN;
  if (!apiUrl || !token) {
    return NextResponse.json({ error: "Persistent market research is not connected yet." }, { status: 503 });
  }
  const limit = request.nextUrl.searchParams.get("limit") || "10";
  try {
    const response = await fetch(
      apiUrl.replace(/\\/$/, "") + "/api/v1/market/research?limit=" + encodeURIComponent(limit),
      { headers: { "X-Vectra-Token": token, Accept: "application/json" }, cache: "no-store", signal: AbortSignal.timeout(15000) },
    );
    const result = await response.json();
    return NextResponse.json(result, { status: response.status });
  } catch {
    return NextResponse.json({ error: "Could not connect to MERX market research." }, { status: 502 });
  }
}
