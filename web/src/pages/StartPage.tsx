import { useEffect, useState, type FormEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { EXAMPLE_AUDIT, getStatus, listAudits, startAudit } from "../api";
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

export default function StartPage() {
  const nav = useNavigate();
  const [params, setParams] = useSearchParams();
  const [url, setUrl] = useState("");
  const [brand, setBrand] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState<AuditStatus | null>(null);
  const [recent, setRecent] = useState<{ id: string; brand: string; url: string; status: string; created_at: string }[]>([]);
  const auditId = params.get("audit");

  useEffect(() => {
    listAudits().then(setRecent).catch(() => setRecent([]));
  }, [auditId]);

  useEffect(() => {
    if (!auditId) return;
    let stop = false;
    const tick = async () => {
      try {
        const s = await getStatus(auditId);
        if (stop) return;
        setStatus(s);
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
      const { id } = await startAudit(url.trim(), brand.trim());
      setStatus(null);
      setParams({ audit: id });
    } catch (err) {
      setError(`Could not start the audit: ${(err as Error).message}`);
    } finally {
      setBusy(false);
    }
  }

  const running = status && (status.status === "queued" || status.status === "running");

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

      <form onSubmit={submit}>
        <div className="ruled">
          <div className="rrow">
            <label htmlFor="url">Help center:</label>
            <input id="url" type="url" required placeholder="https://www.example.com/help" value={url} onChange={(e) => setUrl(e.target.value)} />
          </div>
          <div className="rrow">
            <label htmlFor="brand">Brand:</label>
            <input id="brand" required placeholder="Example" value={brand} onChange={(e) => setBrand(e.target.value)} />
          </div>
        </div>
        <div className="form-foot">
          <p className="note muted small">Public pages only. Claude extracts and writes, Drex makes the calls, code checks what can be checked exactly, and anything uncertain goes to a human.</p>
          <button className="cta" type="submit" disabled={busy || !!running}>
            {running ? "Running" : "Run the audit"}<ChevronRight />
          </button>
        </div>
      </form>
      {error && <div className="error">{error}</div>}

      {auditId && (
        <>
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
        </>
      )}

      {recent.length > 0 && (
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
        </section>
      )}
    </main>
  );
}
