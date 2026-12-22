import type { ReactNode } from "react";

export const ChevronLeft = () => (
  <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" aria-hidden="true">
    <path d="M10 3.5 5.5 8l4.5 4.5" strokeLinecap="square" />
  </svg>
);

export const ExternalIcon = () => (
  <svg viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="1.2" aria-hidden="true">
    <path d="M4.5 2.5h-2v7h7v-2M7 2.5h2.5V5M9.5 2.5 5.5 6.5" strokeLinecap="square" />
  </svg>
);

export function Back({ children, onClick }: { children: ReactNode; onClick: () => void }) {
  return (
    <button type="button" className="back" onClick={onClick}>
      <ChevronLeft />
      <span>{children}</span>
    </button>
  );
}

export function Ext({ href, children }: { href: string; children: ReactNode }) {
  return (
    <a className="ext" href={href} target="_blank" rel="noreferrer noopener">
      {children}
      <ExternalIcon />
    </a>
  );
}

export const pct = (p: number | null | undefined) => `${Math.round((p ?? 0) * 100)}%`;

/** Thin bar in the accent color: the only place, with severity, where the accent appears. */
export function Confidence({ p, label }: { p: number; label: string }) {
  return (
    <div className="conf" title={`Probability ${p.toFixed(3)}`}>
      <div className="bar"><i style={{ width: pct(p) }} /></div>
      <div className="txt">{pct(p)} {label}</div>
    </div>
  );
}

export function Severity({ value }: { value: number }) {
  const n = Math.round(value);
  return (
    <span className="sev" title={`Expected severity ${value.toFixed(2)} of 5`}>
      {[1, 2, 3, 4, 5].map((i) => <i key={i} className={i <= n ? "on" : ""} />)}
    </span>
  );
}

const RISK_LABEL: Record<string, string> = { money: "Money", legal: "Legal", minor: "Minor" };
export const RiskTag = ({ risk }: { risk: string | null }) =>
  risk ? <span className="tag">{RISK_LABEL[risk] ?? risk}</span> : <span className="tag">Different cases</span>;

export const TRIAGE_LABEL: Record<string, string> = { flagged: "Flagged", needs_review: "Needs review", dropped: "Dropped" };

export const pretty = (t: string | null | undefined) => (t ?? "other").replace(/_/g, " ");

export function valueText(v: string, unit: string) {
  if (!unit || unit === "text") return v;
  if (unit === "percent") return `${v}%`;
  if (unit === "USD") return `$${v}`;
  return `${v} ${unit}`;
}

/** Thin chevron for the serif call to action. */
export const ChevronRight = () => (
  <svg viewBox="0 0 16 24" fill="none" stroke="currentColor" strokeWidth="1.2" aria-hidden="true">
    <path d="M4 3l9 9-9 9" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
);

/** The delta mark, drawn like an engraving: outline, inner line and hatching on the shaded face. */
export const DeltaMark = ({ className }: { className?: string }) => (
  <svg className={className} viewBox="0 0 120 120" fill="none" stroke="currentColor" aria-hidden="true">
    <defs>
      <clipPath id="dm-face"><path d="M60 14 22 96h20l18-44z" /></clipPath>
    </defs>
    <g clipPath="url(#dm-face)" strokeWidth="0.9">
      {Array.from({ length: 24 }, (_, i) => <path key={i} d={`M10 ${18 + i * 3.6}h60`} />)}
    </g>
    <path d="M60 10 108 100H12z" strokeWidth="2" strokeLinejoin="round" />
    <path d="M60 34 88 90H32z" strokeWidth="1.1" strokeLinejoin="round" />
    <path d="M24 108h72M36 113h48" strokeWidth="0.9" strokeLinecap="round" />
  </svg>
);

/** Wraps the first match of `pattern` in a marker-pen highlight. */
export function Marked({ text, pattern }: { text: string; pattern: RegExp }) {
  const m = text.match(pattern);
  if (!m || m.index === undefined) return <>{text}</>;
  return <>{text.slice(0, m.index)}<span className="hl">{m[0]}</span>{text.slice(m.index + m[0].length)}</>;
}

const icon = (d: string) => () => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d={d} />
  </svg>
);
export const TabIcons = {
  conflicts: icon("M4 7h13l-3-3M20 17H7l3 3"),
  answers: icon("M4 5h16v11H9l-5 4z M8 9.5h8 M8 12.5h5"),
  shopper: icon("M5 8h14l-1 12H6z M9 8V6a3 3 0 0 1 6 0v2"),
  fixes: icon("M4 20l1-5L16 4l4 4L9 19z M14 6l4 4"),
};
