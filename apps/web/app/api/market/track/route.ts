import { NextRequest, NextResponse } from "next/server";

export const runtime = "nodejs";

export async function POST(request: NextRequest) {
  const apiUrl = process.env.VECTRA_API_URL;
  const token = process.env.VECTRA_API_TOKEN;
  if (!apiUrl || !token) {
    return NextResponse.json({ error: "Persistent price tracking is not connected yet." }, { status: 503 });
  }

  try {
    const body = await request.json();
    const response = await fetch(apiUrl.replace(/\/$/, "") + "/api/v1/market/track", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Vectra-Token": token, "Accept": "application/json" },
      body: JSON.stringify(body),
      cache: "no-store",
    });
    const result = await response.json();
    return NextResponse.json(result, { status: response.status });
  } catch {
    return NextResponse.json({ error: "Could not connect to Vectra's market data service." }, { status: 502 });
  }
}
