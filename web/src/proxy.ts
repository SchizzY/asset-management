import { NextResponse } from "next/server";
import { statsToken } from "@/lib/stats/token";

// /stats is off unless STATS_TOKEN is set (blank counts as unset). Checked here,
// before the page renders, because a page that has started streaming can no longer
// answer with a 404.
export function proxy() {
  if (!statsToken()) return new NextResponse("Not found", { status: 404 });
  return NextResponse.next();
}

export const config = { matcher: ["/stats"] };
