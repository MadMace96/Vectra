import { NextResponse } from "next/server";

export const runtime = "nodejs";

export async function GET() {
  const apiUrl = process.env.VECTRA_API_URL;
  const token = process.env.VECTRA_API_TOKEN;
  if (!apiUrl || !token) {
    return NextResponse.json({ error: "Persistent market tracking is not configured." }, { status: 503 });
  }
  try {
    const response = await fetch(apiUrl.replace(/\/$/, "") + "/api/v1/market/status", {
      headers: { "X-Vectra-Token": token, Accept: "application/json" },
      cache: "no-store",
      signal: AbortSignal.timeout(10000),
    });
    const result = await response.json();
    return NextResponse.json(result, { status: response.status });
  } catch {
    return NextResponse.json({ error: "Could not read MERX market tracking status." }, { status: 502 });
  }
}
