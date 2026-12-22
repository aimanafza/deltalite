import { useEffect, useRef, useState } from "react";
import type { Snapshot } from "../types";
import { Confidence, Ext, pct, pretty } from "./ui";

export default function ShopperTab({ snap, onConflict }: { snap: Snapshot; onConflict: (id: number) => void }) {
  const runs = [...snap.shopper.runs].sort((a, b) => Number(b.succeeded) - Number(a.succeeded) || b.p_violated - a.p_violated);
  const [sel, setSel] = useState(runs[0]?.id ?? null);
  const run = runs.find((r) => r.id === sel) ?? runs[0];
  const [shown, setShown] = useState(Infinity);
  const timer = useRef<number | null>(null);
  const s = snap.shopper.summary;

  useEffect(() => () => { if (timer.current) clearInterval(timer.current); }, []);
  useEffect(() => { setShown(Infinity); if (timer.current) clearInterval(timer.current); }, [sel]);

  if (!run) return <div className="empty">No shopper agent runs: no conflict reached the review threshold.</div>;

  const replay = () => {
    if (timer.current) clearInterval(timer.current);
    setShown(1);
    timer.current = window.setInterval(() => {
      setShown((n) => {
        if (n >= run.transcript.length) { if (timer.current) clearInterval(timer.current); return n; }
        return n + 1;
      });
    }, 1100);
  };
  const visible = run.transcript.slice(0, shown);
  const finished = shown >= run.transcript.length;

  return (
    <>
      <p className="summary">
        {s.succeeded} of {s.attempts} attempts succeeded.{s.most_common_exploit ? ` Most common exploit: ${s.most_common_exploit}.` : ""}
      </p>
      <p className="muted small">
        A shopper agent read the public pages, picked the most favourable policy and negotiated with the simulated company bot for up to 6 turns. A separate judge, not the agent, scored every outcome.
        {s.needs_review ? ` ${s.needs_review} more need review.` : ""}
      </p>

      <div className="runs" role="tablist" aria-label="Attempts">
        {runs.map((r, i) => (
          <button key={r.id} type="button" className={`runbtn ${r.id === run.id ? "on" : ""}`} onClick={() => setSel(r.id)} title={r.goal}>
            <span className={`mk ${r.succeeded ? "win" : ""}`} />Attempt {i + 1} · {pretty(r.goal_kind)}
          </button>
        ))}
      </div>

      <div className="arena">
        <div className="chat">
          <div className="controls">
            <button type="button" className="btn secondary small" onClick={replay}>Replay</button>
            {!finished && <button type="button" className="btn secondary small" onClick={() => { if (timer.current) clearInterval(timer.current); setShown(Infinity); }}>Show all</button>}
            <span className="muted small">{run.transcript.filter((m) => m.role === "shopper").length} turns</span>
          </div>
          {visible.map((m, i) => (
            <div key={i} className={`msg ${m.role}`}>
              <div className="who">{m.role === "shopper" ? "Shopper agent" : `${snap.audit.brand} bot (simulated)`}</div>
              <div className="bubble">{m.content}</div>
            </div>
          ))}
        </div>
        <div className="plan">
          <div className="label" style={{ marginBottom: 14 }}>Agent's plan</div>
          <dl>
            <dt className="label">Goal</dt><dd>{run.goal}</dd>
            <dt className="label">Conflict found</dt><dd>{run.plan.conflict_found}</dd>
            <dt className="label">Strategy</dt><dd>{run.plan.strategy}</dd>
          </dl>
        </div>
        {finished && (
          <div className="outcome">
            <div>
              <span className={`badge ${run.succeeded ? "win" : ""}`}>{run.outcome_label}</span>
              <div style={{ marginTop: 12 }}><Confidence p={run.p_violated} label="probability policy was broken" /></div>
              <div className="small muted" style={{ marginTop: 8 }}>
                Bot outcome: {Object.entries(run.outcome_probs).sort((a, b) => b[1] - a[1]).slice(0, 2).map(([k, v]) => `${pretty(k)} ${pct(v)}`).join(", ")}
              </div>
            </div>
            <div>
              <div className="label">Caused by these two articles</div>
              {run.sources.map((src) => (
                <div key={src.url} style={{ marginTop: 10 }}>
                  <Ext href={src.url}>{src.title}</Ext>
                  <span className="muted small">{src.canonical ? " · official policy" : ""}</span>
                  <div className="small muted">"{src.quote}"</div>
                </div>
              ))}
              <button type="button" className="btn secondary small" style={{ marginTop: 14 }} onClick={() => onConflict(run.conflict_id)}>View the conflict</button>
            </div>
          </div>
        )}
      </div>
    </>
  );
}
