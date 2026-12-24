import { NextRequest, NextResponse } from "next/server";

export const runtime = "nodejs";

export async function GET(request: NextRequest) {
  const apiUrl = process.env.VECTRA_API_URL;
  const token = process.env.VECTRA_API_TOKEN;
  if (!apiUrl || !token) {
    return NextResponse.json({ error: "Persistent market analysis is not connected yet." }, { status: 503 });
  }
  const limitRuns = request.nextUrl.searchParams.get("limit_runs") || "90";
  try {
    const response = await fetch(
      apiUrl.replace(/\/$/, "") + "/api/v1/market/movers/evaluation?limit_runs=" + encodeURIComponent(limitRuns),
      { headers: { "X-Vectra-Token": token, Accept: "application/json" }, cache: "no-store" },
    );
    const result = await response.json();
    return NextResponse.json(result, { status: response.status });
  } catch {
    return NextResponse.json({ error: "Could not connect to MERX market analysis." }, { status: 502 });
  }
}
