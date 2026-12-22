export type Piece = { text: string; kind: "same" | "add" | "del" };

const tokenize = (s: string) => s.match(/\s+|[^\s]+/g) ?? [];

/** Word-level diff (LCS). Whitespace tokens are kept so text reads naturally. */
export function wordDiff(a: string, b: string): { left: Piece[]; right: Piece[] } {
  const x = tokenize(a), y = tokenize(b);
  const n = x.length, m = y.length;
  const norm = (t: string) => t.toLowerCase().replace(/[.,;:!?"'()]/g, "");
  const dp: number[][] = Array.from({ length: n + 1 }, () => new Array(m + 1).fill(0));
  for (let i = n - 1; i >= 0; i--)
    for (let j = m - 1; j >= 0; j--)
      dp[i][j] = norm(x[i]) === norm(y[j]) ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
  const left: Piece[] = [], right: Piece[] = [];
  let i = 0, j = 0;
  const push = (arr: Piece[], text: string, kind: Piece["kind"]) => {
    const last = arr[arr.length - 1];
    if (last && last.kind === kind) last.text += text;
    else arr.push({ text, kind });
  };
  while (i < n && j < m) {
    if (norm(x[i]) === norm(y[j])) {
      push(left, x[i], "same");
      push(right, y[j], "same");
      i++; j++;
    } else if (dp[i + 1][j] >= dp[i][j + 1]) {
      push(left, x[i], /^\s+$/.test(x[i]) ? "same" : "del");
      i++;
    } else {
      push(right, y[j], /^\s+$/.test(y[j]) ? "same" : "add");
      j++;
    }
  }
  while (i < n) push(left, x[i++], "del");
  while (j < m) push(right, y[j++], "add");
  return { left, right };
}

const esc = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

/** Marks where a fact's value (e.g. "24" with unit "hours") appears in its quote. Empty if it doesn't. */
export function markValue(quote: string, value: string, unit: string): Piece[] {
  const v = (value ?? "").trim();
  if (!v || !unit || unit === "text") return [];
  const stem = unit.split(/\s+/)[0].slice(0, 4).toLowerCase();
  const tail = stem && !/^(usd|eur|gbp|perc)/.test(stem) ? `(?:[\\s-]*${esc(stem)}[a-z]*)?(?:\\s+days?)?` : "";
  const re = new RegExp(`[$£€]?(?<![\\d.])${esc(v)}(?![\\d.])${tail}%?`, "i");
  const m = re.exec(quote);
  if (!m) return [];
  const pieces: Piece[] = [];
  if (m.index) pieces.push({ text: quote.slice(0, m.index), kind: "same" });
  pieces.push({ text: m[0], kind: "del" });
  if (m.index + m[0].length < quote.length) pieces.push({ text: quote.slice(m.index + m[0].length), kind: "same" });
  return pieces;
}

const words = (s: string) => s.toLowerCase().replace(/[^\w\s]/g, " ").split(/\s+/).filter(Boolean);

/**
 * What to highlight in two conflicting quotes: the conflicting values when the quotes state them,
 * the word differences when the sentences are mostly the same wording, otherwise nothing.
 */
export function conflictMarks(
  a: { exact_quote: string; value: string; unit: string },
  b: { exact_quote: string; value: string; unit: string },
): { left: Piece[]; right: Piece[] } {
  const plain = (q: string): Piece[] => [{ text: q, kind: "same" }];
  const la = markValue(a.exact_quote, a.value, a.unit), lb = markValue(b.exact_quote, b.value, b.unit);
  if (la.length && lb.length) return { left: la, right: lb.map((p) => (p.kind === "del" ? { ...p, kind: "add" } : p)) };
  const d = wordDiff(a.exact_quote, b.exact_quote);
  const wa = words(a.exact_quote), wb = words(b.exact_quote);
  const changed = d.left.filter((p) => p.kind === "del").reduce((n, p) => n + words(p.text).length, 0)
    + d.right.filter((p) => p.kind === "add").reduce((n, p) => n + words(p.text).length, 0);
  if (changed / Math.max(1, wa.length + wb.length) <= 0.35) return d;
  return { left: la.length ? la : plain(a.exact_quote), right: lb.length ? lb.map((p) => (p.kind === "del" ? { ...p, kind: "add" } : p)) : plain(b.exact_quote) };
}
