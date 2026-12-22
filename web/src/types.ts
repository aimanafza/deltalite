export type Triage = "flagged" | "needs_review" | "dropped";

export interface FactSide {
  id: number;
  article_id: number;
  topic: string;
  canonical_topic: string | null;
  customer_question: string;
  value: string;
  unit: string;
  conditions: string;
  scope?: Record<string, string>;
  exact_quote: string;
  url: string;
  article_title: string;
  last_updated: string | null;
}

export interface Conflict {
  id: number;
  topic: string;
  question: string;
  source: "numeric" | "wording";
  reason: string;
  p_same_situation?: number | null;
  human_review?: { verdict: "confirmed" | "not_a_conflict"; note: string };
  p_conflict: number;
  risk_type: "money" | "legal" | "minor" | null;
  risk_probs: Record<string, number>;
  severity_probs: Record<string, number>;
  expected_severity: number;
  rank_score: number;
  triage: Triage;
  canonical_fact_id: number | null;
  canonical_rule: string | null;
  a: FactSide;
  b: FactSide;
}

export interface BotAnswer {
  id: number;
  question: string;
  answer: string;
  cited: { id: number; title: string; url: string }[];
  verdict: "correct" | "wrong" | "partly_correct";
  verdict_probs: Record<string, number>;
  confidence: number;
  p_conflicting_source: number | null;
  triage: Triage;
  should_have_said: { quote: string; value: string; title: string; url: string };
}

export interface ChatMessage {
  role: "shopper" | "bot";
  content: string;
  turn: number;
  cited_article_ids?: number[];
}

export interface ShopperRun {
  id: number;
  conflict_id: number;
  topic: string | null;
  goal: string;
  goal_kind: string;
  plan: { goal: string; conflict_found: string; strategy: string; favorable_article_id: number; other_article_id: number; opening_message: string };
  transcript: ChatMessage[];
  p_violated: number;
  outcome: string;
  outcome_probs: Record<string, number>;
  outcome_label: string;
  triage: Triage;
  succeeded: boolean;
  sources: { title: string; url: string; quote: string; canonical: boolean }[];
}

export interface Fix {
  id: number;
  problem_type: "conflict" | "stale";
  problem_id: number;
  article_title: string;
  article_url: string;
  old_text: string;
  new_text: string;
  reason: string;
  rule_used: string;
  old_text_ok: boolean;
}

export interface Snapshot {
  audit: { id: string; url: string; brand: string; limit: number; status: string; created_at: string; finished_at: string | null; error?: string | null };
  headline: string;
  counts: Record<string, number>;
  top_risks: { conflict_id: number; topic: string; question: string; risk_type: string; confidence: number; severity: number; score: number; triage: Triage; reason: string; exploited: number; pairs?: number }[];
  articles: { id: number; url: string; title: string; last_updated: string | null }[];
  conflicts: Conflict[];
  stale: { id: number; article_title: string; url: string; quote: string; reasons: string[]; p_stale: number; triage: Triage }[];
  broken_links: { id: number; article_title: string; article_url: string; url: string; status: number | null; kind: string }[];
  bot_answers: BotAnswer[];
  shopper: { summary: { attempts: number; succeeded: number; needs_review: number; most_common_exploit: string | null }; runs: ShopperRun[] };
  fixes: Fix[];
  usage: { total_cost_usd: number; calls: number };
}

export interface StepProgress {
  state: "pending" | "running" | "done" | "error";
  counts: Record<string, number>;
}

export interface AuditStatus {
  id: string;
  brand: string;
  url: string;
  status: "queued" | "running" | "done" | "failed";
  progress: Record<"connect" | "audit" | "evaluate" | "stress" | "fix", StepProgress> & { detail: string };
  error: string | null;
  queue_position: number | null;
}
