import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import type { ApiStatus, ApiStatusLookup, WebSettings } from "@/lib/admin/status";

type State = "ok" | "warning" | "problem" | "off" | "unknown";

const STATE_LABEL: Record<State, string> = {
  ok: "OK",
  warning: "Degraded",
  problem: "Down",
  off: "Off",
  unknown: "Unknown",
};

const STATE_CLASS: Record<State, string> = {
  ok: "border-foreground",
  warning: "border-amber-600 text-amber-800 dark:text-amber-300",
  problem: "border-destructive text-destructive",
  off: "border-border text-muted-foreground",
  unknown: "border-border text-muted-foreground",
};

type Row = { part: string; state: State; detail: string };

const when = (iso: string | null) =>
  iso ? `${new Date(iso).toLocaleString("en-GB", { timeZone: "UTC" })} UTC` : "not since the API started";

const yesNo = (set: boolean) => (set ? "Set" : "Not set");

const API_PROBLEM: Record<Exclude<ApiStatusLookup["kind"], "ok">, string> = {
  not_configured: "The website has no API_URL or API_KEY.",
  refused:
    "The API refused the website. API_KEY must match in both, and the API's AUTH_ISSUER must equal BETTER_AUTH_URL.",
  unreachable: "Not answering.",
};

export function healthRows(api: ApiStatusLookup): Row[] {
  const rows: Row[] = [{ part: "Website", state: "ok", detail: "Answering (you are looking at it)." }];
  if (api.kind !== "ok") {
    rows.push({ part: "API", state: "problem", detail: API_PROBLEM[api.kind] });
    for (const part of ["Database", "Fund prices", "AI summary"]) {
      rows.push({ part, state: "unknown", detail: "The API isn't answering, so this can't be checked." });
    }
    return rows;
  }
  const { checks, marketData, aiSummary } = api.status;
  rows.push({ part: "API", state: "ok", detail: `Answering since ${when(api.status.startedAt)}.` });
  rows.push(
    checks.database === "ok"
      ? { part: "Database", state: "ok", detail: "Answering." }
      : { part: "Database", state: "problem", detail: "Not answering: nobody can submit or open results." },
  );
  const prices = `Last live: ${when(marketData.lastLiveAt)}. Last fallback to saved prices: ${when(marketData.lastFallbackAt)}.`;
  rows.push({
    part: "Fund prices",
    ...(checks.market_data === "live"
      ? { state: "ok" as const, detail: `Live from Yahoo. ${prices}` }
      : checks.market_data === "mixed"
        ? { state: "warning" as const, detail: `Partly saved prices: Yahoo had no figures for some funds last time. ${prices}` }
        : checks.market_data === "snapshot"
          ? { state: "warning" as const, detail: `Using saved prices: Yahoo gave no figures last time. ${prices}` }
          : { state: "unknown" as const, detail: "No one has opened a result since the API started." }),
  });
  const ai =
    `Last answer: ${when(aiSummary.lastSuccessAt)}. Last failure: ${when(aiSummary.lastFailureAt)}` +
    (aiSummary.lastFailureKind ? ` (${aiSummary.lastFailureKind}).` : ".");
  rows.push({
    part: "AI summary",
    ...(checks.ai_summary === "not_configured"
      ? { state: "off" as const, detail: "No OPENROUTER_API_KEY, so results show no AI summary. That's allowed." }
      : checks.ai_summary === "cooling_down"
        ? { state: "warning" as const, detail: `Paused for a minute after a failure. ${ai}` }
        : { state: "ok" as const, detail: `Ready. ${ai}` }),
  });
  return rows;
}

export function settingRows(api: ApiStatusLookup, web: WebSettings): { name: string; value: string }[] {
  const s: ApiStatus | null = api.kind === "ok" ? api.status : null;
  const unknown = "Unknown (the API isn't answering)";
  const issuer = s?.settings.authIssuer ?? null;
  return [
    { name: "Public address (PUBLIC_URL, BETTER_AUTH_URL)", value: web.publicUrl ?? "Not set" },
    {
      name: "API's AUTH_ISSUER",
      value: issuer === null ? unknown : `${issuer} (${issuer === web.publicUrl?.replace(/\/$/, "") ? "matches" : "does NOT match the public address"})`,
    },
    {
      name: "TRUST_PROXY",
      value: web.trustProxy
        ? "On: each visitor's address comes from the reverse proxy"
        : `Off: all visitors share one allowance, ${web.sharedMultiplier}× the per-minute limits`,
    },
    { name: "Submissions per visitor", value: `${web.limits.submitPerMinute} a minute, ${web.limits.submitPerDay} a day` },
    { name: "Result pages per visitor", value: `${web.limits.resultsPerMinute} a minute` },
    { name: "Usage events per visitor", value: `${web.limits.eventsPerMinute} a minute` },
    { name: "STATS_TOKEN (website)", value: yesNo(web.statsTokenSet) },
    { name: "STATS_TOKEN (API)", value: s ? yesNo(s.settings.statsTokenSet) : unknown },
    { name: "OPENROUTER_API_KEY (API)", value: s ? yesNo(s.aiSummary.keySet) : unknown },
    { name: "AI model", value: s?.aiSummary.model ?? unknown },
    { name: "API's allowed hosts", value: s ? s.settings.allowedHosts.join(", ") || "None" : unknown },
    { name: "API's allowed browser origins (CORS)", value: s ? s.settings.corsOrigins.join(", ") || "None" : unknown },
  ];
}

export function AdminView({ api, web }: { api: ApiStatusLookup; web: WebSettings }) {
  const versions = api.kind === "ok" ? api.status.versions : null;
  return (
    <div className="space-y-14">
      <Block id="health" title="Health" blurb="Checked just now. Times are since the API last started.">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Part</TableHead>
              <TableHead>State</TableHead>
              <TableHead>Detail</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {healthRows(api).map((r) => (
              <TableRow key={r.part}>
                <TableCell className="font-medium">{r.part}</TableCell>
                <TableCell>
                  <span className={`inline-block border px-2 py-0.5 text-xs ${STATE_CLASS[r.state]}`}>
                    {STATE_LABEL[r.state]}
                  </span>
                </TableCell>
                <TableCell className="whitespace-normal text-sm">{r.detail}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </Block>

      <Block id="versions" title="Versions" blurb="Every stored result records the versions that produced it.">
        {versions ? (
          <Pairs
            rows={[
              { name: "Risk scorer", value: versions.scorer },
              { name: "Portfolio recommender", value: versions.recommender },
              { name: "AI summary instructions", value: versions.summaryPrompt },
              { name: "Questionnaire format", value: String(versions.input) },
            ]}
          />
        ) : (
          <p className="text-sm text-muted-foreground">Unknown: the API isn&apos;t answering.</p>
        )}
      </Block>

      <Block
        id="settings"
        title="Settings"
        blurb="Changed in .env and applied on restart. Secrets show only whether they are set. Admins are added and removed on the server, never here (see the README)."
      >
        <Pairs rows={settingRows(api, web)} />
      </Block>
    </div>
  );
}

function Block({ id, title, blurb, children }: { id: string; title: string; blurb: string; children: React.ReactNode }) {
  return (
    <section aria-labelledby={id}>
      <h2 id={id} className="text-2xl sm:text-3xl">
        {title}
      </h2>
      <p className="mt-2 max-w-2xl text-sm text-muted-foreground">{blurb}</p>
      <div className="mt-5">{children}</div>
    </section>
  );
}

function Pairs({ rows }: { rows: { name: string; value: string }[] }) {
  return (
    <Table>
      <TableBody>
        {rows.map((r) => (
          <TableRow key={r.name}>
            <TableHead scope="row" className="w-2/5 font-normal whitespace-normal text-muted-foreground">
              {r.name}
            </TableHead>
            <TableCell className="whitespace-normal">{r.value}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}
