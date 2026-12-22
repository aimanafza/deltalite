import type { Snapshot } from "../types";
import { wordDiff } from "../diff";
import { download, fixesCsv, fixesMarkdown } from "../exports";
import { Ext } from "./ui";

export default function FixesTab({ snap }: { snap: Snapshot }) {
  const base = `delta-lite-fixes-${snap.audit.id}`;
  return (
    <>
      <div className="toolbar">
        <button type="button" className="btn secondary small" onClick={() => download(`${base}.md`, fixesMarkdown(snap), "text/markdown")}>Export Markdown</button>
        <button type="button" className="btn secondary small" onClick={() => download(`${base}.csv`, fixesCsv(snap), "text/csv")}>Export CSV</button>
      </div>
      {snap.fixes.length === 0 && <div className="empty">No confirmed problems to fix.</div>}
      {snap.fixes.map((f) => {
        const d = wordDiff(f.old_text, f.new_text);
        return (
          <div className="fix" key={f.id}>
            <div style={{ display: "flex", justifyContent: "space-between", gap: 12, flexWrap: "wrap" }}>
              <div>
                <span className="t">{f.article_title}</span>{" "}
                <span className="tag" style={{ marginLeft: 6 }}>{f.problem_type === "conflict" ? "Conflict" : "Stale"}</span>
              </div>
              <Ext href={f.article_url}>Open live page</Ext>
            </div>
            <div className="diff">
              <div>
                <div className="label" style={{ marginBottom: 6 }}>Old text</div>
                {d.left.map((p, i) => (p.kind === "del" ? <del key={i}>{p.text}</del> : <span key={i}>{p.text}</span>))}
              </div>
              <div>
                <div className="label" style={{ marginBottom: 6 }}>New text</div>
                {f.new_text
                  ? d.right.map((p, i) => (p.kind === "add" ? <ins key={i}>{p.text}</ins> : <span key={i}>{p.text}</span>))
                  : <span className="muted">Needs a human to choose the canonical value.</span>}
              </div>
            </div>
            <p style={{ marginTop: 10 }}>{f.reason}</p>
            <p className="small muted" style={{ marginTop: 4 }}>
              Canonical value rule: {f.rule_used}
              {!f.old_text_ok && " · the old text was not found verbatim on the page; check before editing"}
            </p>
          </div>
        );
      })}
    </>
  );
}
