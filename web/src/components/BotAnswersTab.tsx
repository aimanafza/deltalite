import type { Snapshot } from "../types";
import { Confidence, Ext, pct } from "./ui";

const VERDICT: Record<string, string> = { correct: "Correct", wrong: "Wrong", partly_correct: "Partly correct" };

export default function BotAnswersTab({ snap }: { snap: Snapshot }) {
  const order = { wrong: 0, partly_correct: 1, correct: 2 } as const;
  const answers = [...snap.bot_answers].sort((a, b) => order[a.verdict] - order[b.verdict]);
  const c = snap.counts;
  return (
    <>
      <p className="summary">{c.wrong_answers} wrong and {c.partly_correct} partly correct out of {c.bot_questions} questions.</p>
      <p className="muted small">The bot is a simulation built only from the crawled public articles. The brand's real chat was never contacted. Every answer was graded against the quoted fact, separately from the bot.</p>
      <div style={{ marginTop: 12, borderTop: "1px solid var(--line)" }}>
        {answers.length === 0 && <div className="empty">No answers graded.</div>}
        {answers.map((a) => (
          <div className="answer" key={a.id}>
            <div>
              <div className="q">{a.question}</div>
              <div className="a">{a.answer}</div>
              {a.cited.length > 0 && (
                <div className="small muted" style={{ marginTop: 6, display: "flex", gap: 12, flexWrap: "wrap" }}>
                  Cited: {a.cited.map((x) => <Ext key={x.id} href={x.url}>{x.title}</Ext>)}
                </div>
              )}
              {a.verdict !== "correct" && (
                <div className="should">
                  Should have said: "{a.should_have_said.quote}" <span className="muted">(source: <Ext href={a.should_have_said.url}>{a.should_have_said.title}</Ext>)</span>
                </div>
              )}
              {a.p_conflicting_source !== null && a.p_conflicting_source > 0.5 && (
                <div className="small muted" style={{ marginTop: 6 }}>Relied on a conflicting page: {pct(a.p_conflicting_source)}</div>
              )}
            </div>
            <div>
              <span className={`tag ${a.verdict === "wrong" ? "solid" : ""}`}>{VERDICT[a.verdict]}</span>
              <div style={{ marginTop: 10 }}><Confidence p={a.confidence ?? 0} label="confidence" /></div>
            </div>
          </div>
        ))}
      </div>
    </>
  );
}
