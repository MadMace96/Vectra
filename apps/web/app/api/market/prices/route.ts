import { NextRequest, NextResponse } from "next/server";

export const runtime = "nodejs";

export async function GET(request: NextRequest) {
  const apiUrl = process.env.VECTRA_API_URL;
  const token = process.env.VECTRA_API_TOKEN;
  const printingId = request.nextUrl.searchParams.get("printingId");
  const days = request.nextUrl.searchParams.get("days") || "365";
  if (!apiUrl || !token) {
    return NextResponse.json({ error: "Persistent price tracking is not connected yet." }, { status: 503 });
  }
  if (!printingId || !/^[0-9a-f-]{36}$/i.test(printingId)) {
    return NextResponse.json({ error: "A valid printingId is required." }, { status: 400 });
  }
  try {
    const response = await fetch(
      apiUrl.replace(/\/$/, "") + "/api/v1/market/prices/" + encodeURIComponent(printingId) + "?days=" + encodeURIComponent(days),
      { headers: { "X-Vectra-Token": token, "Accept": "application/json" }, cache: "no-store" },
    );
    const result = await response.json();
    return NextResponse.json(result, { status: response.status });
  } catch {
    return NextResponse.json({ error: "Could not connect to Vectra's market data service." }, { status: 502 });
  }
}
