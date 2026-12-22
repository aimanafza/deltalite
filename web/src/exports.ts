import type { Snapshot } from "./types";

export function fixesMarkdown(s: Snapshot): string {
  const out = [
    `# Suggested fixes: ${s.audit.brand}`,
    "",
    `Audit ${s.audit.id} of ${s.audit.url}. These are possible inconsistencies flagged by an automated audit; each needs a human check before it is changed.`,
    "",
  ];
  s.fixes.forEach((f, i) => {
    out.push(`## ${i + 1}. ${f.article_title}`, "", `Page: ${f.article_url}`, "", "Old text:", "", `> ${f.old_text}`, "");
    if (f.new_text) out.push("New text:", "", `> ${f.new_text}`, "");
    else out.push("New text: needs a human to choose the canonical value.", "");
    out.push(`Reason: ${f.reason}`, "", `Canonical value rule: ${f.rule_used}`, "");
    if (!f.old_text_ok) out.push("Note: the old text was not found verbatim on the page; check it before editing.", "");
  });
  return out.join("\n");
}

const cell = (v: unknown) => {
  const s = String(v ?? "");
  return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
};

export function fixesCsv(s: Snapshot): string {
  const head = ["article_title", "article_url", "problem_type", "old_text", "new_text", "reason", "rule_used", "old_text_verified"];
  const rows = s.fixes.map((f) => [f.article_title, f.article_url, f.problem_type, f.old_text, f.new_text, f.reason, f.rule_used, f.old_text_ok ? "True" : "False"]);
  return [head, ...rows].map((r) => r.map(cell).join(",")).join("\r\n") + "\r\n";
}

export function download(name: string, text: string, type: string) {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
