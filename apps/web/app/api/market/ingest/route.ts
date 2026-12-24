import { NextRequest, NextResponse } from "next/server";

export const runtime = "nodejs";
export const maxDuration = 60;

export async function GET(request: NextRequest) {
  const expected = process.env.CRON_SECRET;
  const authorization = request.headers.get("authorization");
  if (!expected || authorization !== "Bearer " + expected) {
    return NextResponse.json({ error: "Unauthorized." }, { status: 401 });
  }
  const apiUrl = process.env.VECTRA_API_URL;
  const token = process.env.VECTRA_API_TOKEN;
  if (!apiUrl || !token) {
    return NextResponse.json({ error: "Market API is not configured." }, { status: 503 });
  }
  try {
    const response = await fetch(apiUrl.replace(/\/$/, "") + "/api/v1/market/ingest/daily", {
      method: "POST",
      headers: { "X-Vectra-Token": token, Accept: "application/json" },
      cache: "no-store",
      signal: AbortSignal.timeout(55000),
    });
    const result = await response.json();
    return NextResponse.json(result, { status: response.status });
  } catch {
    return NextResponse.json({ error: "Daily market ingestion could not reach the API." }, { status: 502 });
  }
}
