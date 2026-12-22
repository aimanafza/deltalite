import { useEffect, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { EXAMPLE_AUDIT, getSnapshot } from "../api";
import type { Snapshot } from "../types";
import { Back, Confidence, Ext, Marked, RiskTag, Severity, TabIcons } from "../components/ui";
import ConflictsTab from "../components/ConflictsTab";
import BotAnswersTab from "../components/BotAnswersTab";
import ShopperTab from "../components/ShopperTab";
import FixesTab from "../components/FixesTab";

const TABS = [
  { key: "conflicts", name: "Conflicts" },
  { key: "answers", name: "Bot answers" },
  { key: "shopper", name: "Shopper agent" },
  { key: "fixes", name: "Fixes" },
] as const;
type TabKey = (typeof TABS)[number]["key"];

export default function ReportPage() {
  const { id = "" } = useParams();
  const nav = useNavigate();
  const [params, setParams] = useSearchParams();
  const [snap, setSnap] = useState<Snapshot | null>(null);
  const [error, setError] = useState<string | null>(null);
  const tab = (params.get("tab") as TabKey) || "conflicts";
  const openConflict = params.get("conflict");

  useEffect(() => {
    getSnapshot(id).then(setSnap).catch((e) => setError((e as Error).message));
  }, [id]);

  const setTab = (t: TabKey) => setParams({ tab: t });
  const showConflict = (cid: number) => setParams({ tab: "conflicts", conflict: String(cid) });

  if (error) return (
    <main className="wrap">
      <Back onClick={() => nav("/")}>New audit</Back>
      <h1 className="headline">{error === "missing" ? "There is no audit with this link." : "This report could not be loaded."}</h1>
      <p className="sub">{error === "missing" ? `Audit links look like /audits/${EXAMPLE_AUDIT}. Check the link, or open the example report.` : error}</p>
      <div className="actions">
        <button type="button" className="btn" onClick={() => nav(`/audits/${EXAMPLE_AUDIT}`)}>See an example report</button>
        <button type="button" className="btn secondary" onClick={() => nav("/")}>Run a new audit</button>
      </div>
    </main>
  );
  if (!snap) return <main className="wrap loading">Loading report</main>;

  const c = snap.counts;
  const cards: { num: number; label: string; of: string; hot?: boolean }[] = [
    { num: c.facts, label: "Facts extracted", of: `${c.facts_dropped} ${c.facts_dropped === 1 ? "quote" : "quotes"} rejected` },
    { num: c.conflicts, hot: c.conflicts > 0, label: "Conflicts", of: `${c.conflicts_review} need review` },
    { num: c.stale, label: "Stale facts", of: `${c.stale_review} need review` },
    { num: c.broken_links, label: "Broken links", of: c.blocked_links ? `pages that return an error · ${c.blocked_links} more refused our checker (not broken)` : "pages that return an error" },
    { num: c.wrong_answers, label: "Wrong bot answers", of: `of ${c.bot_questions} questions` },
    { num: c.exploits, hot: c.exploits > 0, label: "Exploits found", of: `of ${c.attempts} attempts` },
  ];
  const tabCount: Record<TabKey, number> = {
    conflicts: c.conflicts + c.conflicts_review,
    answers: c.bot_questions,
    shopper: c.attempts,
    fixes: snap.fixes.length,
  };

  return (
    <main className="wrap">
      <Back onClick={() => nav("/")}>New audit</Back>
      <h1 className="headline"><Marked text={snap.headline} pattern={/conflicting answers|wrong answers?|exploit\w*|stale|broken links?/i} /></h1>
      <p className="sub">
        {snap.audit.brand} · {c.articles} public articles from <Ext href={snap.audit.url}>{snap.audit.url.replace(/^https?:\/\//, "")}</Ext>
        {" "}· {new Date(snap.audit.finished_at ?? snap.audit.created_at).toLocaleDateString()} · possible inconsistencies flagged by an automated audit
      </p>
      {snap.audit.error && <div className="error notice">{snap.audit.error.replace(/ Finish with:.*$/, "")}</div>}

      <div className="cards">
        {cards.map((k) => (
          <div className={`card ${k.hot ? "hot" : ""}`} key={k.label}>
            <div className="lab">{k.label}</div>
            <div className="num"><span>{k.num}</span></div>
            <div className="of">{k.of}</div>
          </div>
        ))}
      </div>

      <section className="section">
        <h2 className="display">Top risks</h2>
        {snap.top_risks.length === 0 && <div className="empty">No conflicts above the review threshold.</div>}
        {snap.top_risks.map((r, i) => (
          <button type="button" className="risk" key={r.conflict_id} onClick={() => showConflict(r.conflict_id)}>
            <span className="rank">{i + 1}</span>
            <span>
              <span className="t">{r.topic}</span>
              <span className="why">{r.reason}{r.pairs && r.pairs > 1 ? ` · ${r.pairs} page pairs` : ""}{r.exploited ? ` · exploited ${r.exploited}x by the shopper agent` : ""}</span>
              <div className="qline">
                <Severity value={r.severity} />
                <span className="muted small">{r.question}</span>
              </div>
            </span>
            <Confidence p={r.confidence} label="conflict" />
            <span className="tagcell"><RiskTag risk={r.risk_type} /></span>
          </button>
        ))}
      </section>

      <nav className="tabs" role="tablist">
        {TABS.map((t) => (
          <button key={t.key} role="tab" aria-selected={tab === t.key} className={`tab ${tab === t.key ? "on" : ""}`} onClick={() => setTab(t.key)}>
            {(() => { const I = TabIcons[t.key]; return <I />; })()}
            <span className="nm">{t.name}</span><span className="n">{tabCount[t.key]}</span>
          </button>
        ))}
      </nav>

      {tab === "conflicts" && (
        <ConflictsTab snap={snap} openId={openConflict ? Number(openConflict) : null}
          onOpen={(cid) => setParams(cid ? { tab: "conflicts", conflict: String(cid) } : { tab: "conflicts" })} />
      )}
      {tab === "answers" && <BotAnswersTab snap={snap} />}
      {tab === "shopper" && <ShopperTab snap={snap} onConflict={showConflict} />}
      {tab === "fixes" && <FixesTab snap={snap} />}

      <p className="muted foot">
        Audit {snap.audit.id} · {snap.usage.calls} model calls · ${snap.usage.total_cost_usd.toFixed(2)} total
      </p>
    </main>
  );
}
