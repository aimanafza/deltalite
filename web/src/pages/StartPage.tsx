import { useEffect, useState, type FormEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { EXAMPLE_AUDIT, getAccess, getStatus, listAudits, startAudit, type Access } from "../api";
import type { AuditStatus } from "../types";
import { DeltaMark, ChevronRight } from "../components/ui";

const STEPS = [
  { key: "connect", name: "Connect" },
  { key: "audit", name: "Audit" },
  { key: "evaluate", name: "Evaluate" },
  { key: "stress", name: "Stress test" },
  { key: "fix", name: "Fix" },
] as const;

// Which running counts each step shows, in order, with their labels.
const COUNT_LABELS: Record<string, [string, string][]> = {
  connect: [["articles", "articles read"], ["pages", "pages visited"]],
  audit: [["facts", "facts found"], ["conflicts", "conflicts flagged"], ["needs_review", "need review"], ["stale", "stale facts"], ["broken_links", "broken links"]],
  evaluate: [["answered", "answers graded"], ["wrong", "wrong answers"]],
  stress: [["attempts", "attempts"], ["exploits", "exploits found"]],
  fix: [["fixes", "fixes written"]],
};

// Share of a typical run's time each step takes (from the Vinted run), used to fill the bar.
const WEIGHTS: Record<string, number> = { connect: 0.12, audit: 0.25, evaluate: 0.06, stress: 0.52, fix: 0.05 };
const BOXES = 20;

// Within a running step, use its own counters where they say how far along it is.
function stepShare(key: string, counts: Record<string, number> = {}): number {
  if (key === "connect" && counts.articles !== undefined) return Math.min(1, counts.articles / 50);
  if (key === "evaluate" && counts.answered !== undefined) return Math.min(1, counts.answered / 20);
  if (key === "stress" && counts.attempts !== undefined) return Math.min(1, counts.attempts / 20);
  return 0.4;
}

function fraction(status: AuditStatus | null): number {
  if (!status) return 0;
  if (status.status === "done") return 1;
  let f = 0;
  for (const { key } of STEPS) {
    const p = status.progress?.[key];
    if (p?.state === "done") f += WEIGHTS[key];
    else if (p?.state === "running") f += WEIGHTS[key] * stepShare(key, p.counts);
  }
  return Math.min(0.99, f);
}

function BoxBar({ status }: { status: AuditStatus | null }) {
  const f = fraction(status);
  const filled = Math.floor(f * BOXES);
  const live = status?.status === "running" || status?.status === "queued";
  const failed = status?.status === "failed";
  const left = Math.max(1, Math.round((1 - f) * 15));
  return (
    <div className="boxbar-wrap">
      <div className="boxbar" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(f * 100)}>
        {Array.from({ length: BOXES }, (_, i) => (
          <span key={i} className={`box ${i < filled ? "full" : i === filled && live ? "now" : ""} ${failed && i === filled ? "stop" : ""}`} />
        ))}
      </div>
      <div className="boxbar-meta">
        <span className="pct">{Math.round(f * 100)}%</span>
        <span className="muted small">
          {status?.status === "queued" ? "Waiting for the run ahead to finish"
            : status?.status === "done" ? "Done"
            : failed ? "Stopped"
            : `About ${left} ${left === 1 ? "minute" : "minutes"} left`}
        </span>
      </div>
    </div>
  );
}

export default function StartPage() {
  const nav = useNavigate();
  const [params, setParams] = useSearchParams();
  const [site, setSite] = useState("");
  const [code, setCode] = useState("");
  const [access, setAccess] = useState<Access | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState<AuditStatus | null>(null);
  const [recent, setRecent] = useState<{ id: string; brand: string; url: string; status: string; created_at: string }[]>([]);
  const auditId = params.get("audit");

  useEffect(() => {
    listAudits().then(setRecent).catch(() => setRecent([]));
    getAccess().then(setAccess).catch(() => setAccess(null));
  }, [auditId]);

  useEffect(() => {
    if (!auditId) return;
    let stop = false;
    const tick = async () => {
      try {
        const s = await getStatus(auditId);
        if (stop) return;
        setStatus((prev) => {
          if (prev?.status !== s.status) listAudits().then(setRecent).catch(() => {});
          return s;
        });
        if (s.status === "done") {
          setTimeout(() => nav(`/audits/${auditId}`), 900);
          return;
        }
        if (s.status === "failed") return;
      } catch (e) {
        if (!stop) setError((e as Error).message);
      }
      if (!stop) setTimeout(tick, 1500);
    };
    tick();
    return () => { stop = true; };
  }, [auditId, nav]);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const { id } = await startAudit(site, code.trim());
      setCode("");
      setStatus(null);
      setParams({ audit: id });
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const running = status && (status.status === "queued" || status.status === "running");
  const done = recent.filter((a) => a.status === "done" && a.id !== auditId && a.id !== EXAMPLE_AUDIT);
  const ready = [
    ...done.map((a) => ({ id: a.id, brand: a.brand, note: a.url.replace(/^https?:\/\//, "") })),
    { id: EXAMPLE_AUDIT, brand: "Vinted US", note: "Example report, 50 public articles" },
  ];

  return (
    <main className="wrap">
      <section className="hero">
        <div className="arch">
          <DeltaMark className="glyph" />
          <div className="word">Delta Lite</div>
          <div className="tagline">Help center audit</div>
        </div>
        <div>
          <h1 className="hero-title">
            <span className="q">“</span>Read your help center the way a customer&rsquo;s agent <span className="hl">will.”</span>
          </h1>
          <p className="hero-by">Connect, audit, evaluate, stress test, fix</p>
          <div className="actions">
            <Link className="btn" to={`/audits/${EXAMPLE_AUDIT}`}>See an example report</Link>
            <span className="muted small">Vinted US help center, 50 public articles, already run</span>
          </div>
        </div>
      </section>

      {access && access.runs_left === 0 && !auditId && (
        <div className="closed">
          <h2 className="display">{access.runs_used > 0 ? "Runs used" : "Runs closed"}</h2>
          <p className="sub">{access.runs_used > 0
            ? `This demo allowed ${access.runs_used} live ${access.runs_used === 1 ? "audit" : "audits"}, and ${access.runs_used === 1 ? "it has" : "they have"} run. The reports below and the example stay open to read.`
            : "Live audits are not open right now. The example report shows a full run."}</p>
        </div>
      )}
      {access && access.runs_left > 0 && (
        <form onSubmit={submit}>
          <h2 className="display pick-title">Choose a help center</h2>
          <p className="sub">Each of these was checked first: public pages, crawling allowed, no bot wall. A run takes about 15 minutes.</p>
          <div className="sites" role="radiogroup" aria-label="Help center">
            {access.sites.map((s) => (
              <label key={s.id} className={`site ${site === s.id ? "on" : ""}`}>
                <input type="radio" name="site" value={s.id} checked={site === s.id} onChange={() => setSite(s.id)} required />
                <span className="tick" aria-hidden="true" />
                <span className="b">{s.brand}</span>
                <span className="u">{s.url.replace(/^https?:\/\//, "")}</span>
                <span className="blurb">{s.blurb}</span>
              </label>
            ))}
          </div>
          <div className="ruled">
            <div className="rrow">
              <label htmlFor="code">Access code:</label>
              <input id="code" required autoComplete="off" spellCheck={false} placeholder="One-time code" value={code} onChange={(e) => setCode(e.target.value)} />
            </div>
          </div>
          <div className="form-foot">
            <p className="note muted small">Runs are by invitation: each code starts one audit. Public pages only. Every finding links to its source page and quote, and anything uncertain goes to a human.</p>
            <button className="cta" type="submit" disabled={busy || !!running || !site || !code.trim()}>
              {running ? "Running" : "Run the audit"}<ChevronRight />
            </button>
          </div>
        </form>
      )}
      {error && <div className="error">{error}</div>}

      {auditId && (
        <>
          <BoxBar status={status} />
          <div className="progress" aria-live="polite">
            {STEPS.map((s, i) => {
              const p = status?.progress?.[s.key];
              const state = p?.state ?? "pending";
              const lines = (COUNT_LABELS[s.key] ?? []).filter(([k]) => p?.counts?.[k] !== undefined).slice(0, 3);
              return (
                <div key={s.key} className={`pstep ${state}`}>
                  <span className="no">{i + 1}</span>
                  <div className="name"><span className="dot" />{s.name}</div>
                  <div className="counts">
                    {lines.map(([k, label]) => <span key={k}><b>{p!.counts[k]}</b> {label}</span>)}
                    {state === "pending" && <span className="muted">Waiting</span>}
                  </div>
                </div>
              );
            })}
          </div>
          <div className="detail">
            {status?.status === "queued" && `Queued${status.queue_position ? `, position ${status.queue_position}` : ""}`}
            {status?.status === "running" && status.progress.detail}
            {status?.status === "failed" && `Audit failed: ${status.error}`}
            {status?.status === "done" && "Report ready. Opening it now."}
          </div>
          {running && (
            <section className="wait">
              <h2 className="display">While you wait</h2>
              <p className="sub">These reports are finished and open to read. This page keeps running, and opens your report when it is ready.</p>
              {ready.map((a) => (
                <div className="recent-row" key={a.id}>
                  <div>
                    <div className="b">{a.brand}</div>
                    <div className="muted small">{a.note}</div>
                  </div>
                  <a className="btn secondary small" href={`/audits/${a.id}`} target="_blank" rel="noreferrer">Read report</a>
                </div>
              ))}
            </section>
          )}
        </>
      )}

      {!running && (
        <section className="recent">

          <h2 className="display">Recent</h2>
          {recent.slice(0, 8).map((a) => (
            <div className="recent-row" key={a.id}>
              <div>
                <div className="b">{a.brand}</div>
                <div className="muted small">{a.url.replace(/^https?:\/\//, "")}</div>
              </div>
              {a.status === "done"
                ? <Link className="btn secondary small" to={`/audits/${a.id}`}>Open report</Link>
                : <span className="muted small">{a.status}</span>}
            </div>
          ))}
          {!recent.some((a) => a.id === EXAMPLE_AUDIT) && (
            <div className="recent-row">
              <div>
                <div className="b">Vinted US</div>
                <div className="muted small">Example report, 50 public articles</div>
              </div>
              <Link className="btn secondary small" to={`/audits/${EXAMPLE_AUDIT}`}>Open report</Link>
            </div>
          )}
        </section>
      )}
    </main>
  );
}
