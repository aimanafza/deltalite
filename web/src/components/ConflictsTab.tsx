import { useEffect, useState } from "react";
import type { Conflict, Snapshot, Triage } from "../types";
import { conflictMarks, type Piece } from "../diff";
import { Back, Confidence, Ext, RiskTag, Severity, TRIAGE_LABEL, pct, pretty, valueText } from "./ui";

type Filter = "all" | Triage;
const FILTERS: [Filter, string][] = [["all", "All"], ["flagged", "Flagged"], ["needs_review", "Needs review"], ["dropped", "Dropped"]];

export default function ConflictsTab({ snap, openId, onOpen }: { snap: Snapshot; openId: number | null; onOpen: (id: number | null) => void }) {
  const [filter, setFilter] = useState<Filter>("all");
  const rows = snap.conflicts.filter((c) => (filter === "all" ? c.triage !== "dropped" : c.triage === filter));
  const open = snap.conflicts.find((c) => c.id === openId) ?? null;

  return (
    <>
      <div className="filters">
        {FILTERS.map(([k, label]) => {
          const n = k === "all" ? snap.conflicts.filter((c) => c.triage !== "dropped").length : snap.conflicts.filter((c) => c.triage === k).length;
          return <button key={k} type="button" className={`chip ${filter === k ? "on" : ""}`} onClick={() => setFilter(k)}>{label} {n}</button>;
        })}
      </div>
      <p className="muted small" style={{ marginBottom: 12 }}>Ranked by severity times confidence. "All" hides conflicts Drex scored below the review threshold; the Dropped filter shows them.</p>
      <div className="rows">
        {rows.length === 0 && <div className="empty">Nothing here.</div>}
        {rows.map((c) => (
          <button type="button" key={c.id} className={`row ${openId === c.id ? "sel" : ""}`} onClick={() => onOpen(c.id)}>
            <div>
              <div className="topic">{pretty(c.topic)}</div>
              <div className="muted small" style={{ marginTop: 4 }}>{c.question}</div>
              <div style={{ marginTop: 8 }}><Severity value={c.expected_severity} /></div>
            </div>
            <div className="says">
              {[c.a, c.b].map((f) => (
                <div key={f.id}>
                  <div className="src">{f.article_title}</div>
                  <div className="val">{valueText(f.value, f.unit)}</div>
                  <div className="small muted">{f.exact_quote.length > 120 ? f.exact_quote.slice(0, 118) + "..." : f.exact_quote}</div>
                </div>
              ))}
            </div>
            <div><RiskTag risk={c.risk_type} /></div>
            <Confidence p={c.p_conflict} label="conflict" />
          </button>
        ))}
      </div>
      {open && <ConflictPanel c={open} onClose={() => onOpen(null)} />}
    </>
  );
}

function Highlight({ pieces }: { pieces: Piece[] }) {
  return <>{pieces.map((p, i) => (p.kind === "same" ? <span key={i}>{p.text}</span> : <mark key={i} className={p.kind}>{p.text}</mark>))}</>;
}

function ConflictPanel({ c, onClose }: { c: Conflict; onClose: () => void }) {
  useEffect(() => {
    const esc = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", esc);
    document.body.style.overflow = "hidden";
    return () => { window.removeEventListener("keydown", esc); document.body.style.overflow = ""; };
  }, [onClose]);
  const d = conflictMarks(c.a, c.b);
  const sides = [{ f: c.a, pieces: d.left }, { f: c.b, pieces: d.right }];
  const sevs = Object.entries(c.severity_probs).sort(([a], [b]) => Number(a) - Number(b));
  return (
    <>
      <div className="panel-back" onClick={onClose} />
      <aside className="panel" role="dialog" aria-label="Conflict detail">
        <Back onClick={onClose}>Back to conflicts</Back>
        <h3>{pretty(c.topic)}</h3>
        <p className="muted" style={{ marginTop: 4 }}>{c.question}</p>
        <div style={{ display: "flex", gap: 16, alignItems: "center", marginTop: 14, flexWrap: "wrap" }}>
          <Confidence p={c.p_conflict} label="conflict" />
          <RiskTag risk={c.risk_type} />
          <span className="tag">{TRIAGE_LABEL[c.triage]}</span>
          <Severity value={c.expected_severity} />
        </div>
        <div className="side">
          {sides.map(({ f, pieces }) => (
            <div key={f.id}>
              <div className="meta">{f.article_title}{c.canonical_fact_id === f.id && <span className="canon"> | canonical</span>}</div>
              <p className="quote">“<Highlight pieces={pieces} />”</p>
              {f.conditions && <p className="small muted">Conditions: {f.conditions}</p>}
              <p className="small muted">Last updated: {f.last_updated ?? "not shown"}</p>
              <div style={{ marginTop: 10 }}><Ext href={f.url}>Open live page</Ext></div>
            </div>
          ))}
        </div>
        <dl className="kv">
          <dt>Found by</dt><dd>{c.source === "numeric" ? "Code: the numbers differ" : "Claude normalised the wording"} ({c.reason})</dd>
          <dt>Drex: is a conflict</dt><dd>{pct(c.p_conflict)} yes</dd>
          <dt>Drex: risk</dt><dd className="probs">{Object.entries(c.risk_probs).sort((a, b) => b[1] - a[1]).map(([k, v]) => <span key={k}>{k} {pct(v)}</span>)}</dd>
          <dt>Drex: severity</dt><dd className="probs">{sevs.map(([k, v]) => <span key={k}>{k}/5 {pct(v)}</span>)} <span>expected {c.expected_severity.toFixed(2)}</span></dd>
          <dt>Canonical value</dt><dd>{c.canonical_rule ?? "not decided"}</dd>
        </dl>
      </aside>
    </>
  );
}
