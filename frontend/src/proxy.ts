import { NextResponse, type NextRequest } from "next/server";

// Access gate for the whole site (pages AND /api/team/*). Without it, anyone who finds the Vercel URL
// could spend your model tokens. Uses HTTP Basic auth, so the browser shows its own login prompt.
// Set APP_PASSWORD (long and random) in Vercel. Optional: APP_USERNAME (default "team").
// In production a missing APP_PASSWORD blocks everything (fails closed) instead of leaving the app open.

function safeEqual(a: string, b: string): boolean {
  let diff = a.length ^ b.length;
  for (let i = 0; i < Math.max(a.length, b.length); i++) diff |= (a.charCodeAt(i) || 0) ^ (b.charCodeAt(i) || 0);
  return diff === 0;
}

function challenge(status: number, body: string) {
  return new NextResponse(body, {
    status,
    headers: { "WWW-Authenticate": 'Basic realm="AI Development Team", charset="UTF-8"', "Cache-Control": "no-store" },
  });
}

export function proxy(request: NextRequest) {
  const password = process.env.APP_PASSWORD;
  if (!password) {
    if (process.env.NODE_ENV !== "production") return NextResponse.next();   // local development only
    return new NextResponse("Server is not configured: set APP_PASSWORD.", { status: 503, headers: { "Cache-Control": "no-store" } });
  }
  const header = request.headers.get("authorization") || "";
  if (header.startsWith("Basic ")) {
    try {
      const decoded = atob(header.slice(6));
      const split = decoded.indexOf(":");
      const user = decoded.slice(0, split), pass = decoded.slice(split + 1);
      if (split >= 0 && safeEqual(user, process.env.APP_USERNAME || "team") && safeEqual(pass, password)) return NextResponse.next();
    } catch { /* malformed header: fall through to the challenge */ }
  }
  return challenge(401, "Authentication required.");
}

export const config = { matcher: "/((?!_next/static|_next/image).*)" };
