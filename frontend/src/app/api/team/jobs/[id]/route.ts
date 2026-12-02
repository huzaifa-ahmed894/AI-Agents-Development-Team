import { forward, isRunId } from "@/lib/backend";

export const runtime = "nodejs";

export async function GET(request: Request, ctx: RouteContext<"/api/team/jobs/[id]">) {
  const { id } = await ctx.params;
  const after = Number(new URL(request.url).searchParams.get("after") ?? "0");
  if (!isRunId(id) || !Number.isInteger(after) || after < 0 || after > 10_000) {
    return Response.json({ error: "Invalid job." }, { status: 400 });
  }
  return forward(`api/team/jobs/${id}?after=${after}`);
}
