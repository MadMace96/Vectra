import { NextRequest, NextResponse } from "next/server";

export const runtime = "nodejs";

async function proxy(request: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  const apiUrl = process.env.VECTRA_API_URL;
  const token = process.env.VECTRA_API_TOKEN;
  if (!apiUrl || !token) return NextResponse.json({ error: "Portfolio service is not connected." }, { status: 503 });
  const { path } = await context.params;
  const safePath = path.map((part) => encodeURIComponent(part)).join("/");
  try {
    const response = await fetch(apiUrl.replace(/\/$/, "") + "/api/v1/portfolio/" + safePath, {
      method: request.method,
      headers: { "X-Vectra-Token": token, Accept: "application/json", ...(request.method !== "GET" ? { "Content-Type": "application/json" } : {}) },
      ...(request.method !== "GET" ? { body: await request.text() } : {}),
      cache: "no-store",
    });
    const result = await response.json();
    return NextResponse.json(result, { status: response.status });
  } catch {
    return NextResponse.json({ error: "Could not connect to Vectra's portfolio service." }, { status: 502 });
  }
}

export const GET = proxy;
export const POST = proxy;
