import type { AuditStatus, Snapshot } from "./types";

/** The saved audit the start page offers as an example (the Vinted US run). */
export const EXAMPLE_AUDIT = (import.meta.env.VITE_EXAMPLE_AUDIT as string | undefined) || "7fae6b91";

/** API origin. Accepts "api.example.com" as well as "https://api.example.com/": without a scheme the
 * browser would treat it as a path on this site and get this site's own page back. */
const RAW = ((import.meta.env.VITE_API_URL as string | undefined) ?? "").trim().replace(/\/+$/, "");
const BASE = RAW && !/^https?:\/\//.test(RAW) ? `https://${RAW}` : RAW;

async function json<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let msg = `${res.status}`;
    try {
      const body = await res.json();
      msg = body.detail ?? msg;
    } catch {
      /* not JSON */
    }
    throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
  }
  if (!(res.headers.get("content-type") ?? "").includes("json")) {
    throw new Error("The API address is not set for this site, so it answered with a web page instead of data");
  }
  return res.json() as Promise<T>;
}

export type Site = { id: string; brand: string; url: string; blurb: string };
export type Access = { runs_left: number; runs_used: number; max_runs: number; sites: Site[] };

export async function getAccess(): Promise<Access> {
  return json(await fetch(`${BASE}/api/access`));
}

export async function startAudit(site: string, code: string): Promise<{ id: string }> {
  return json(await fetch(`${BASE}/api/audits`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ site, code }),
  }));
}

export async function getStatus(id: string): Promise<AuditStatus> {
  return json(await fetch(`${BASE}/api/audits/${id}/status`));
}

export async function listAudits(): Promise<{ id: string; brand: string; url: string; status: string; created_at: string }[]> {
  return json(await fetch(`${BASE}/api/audits`));
}

/** The saved snapshot: from the API, or from a static copy bundled with the site so demos work offline. */
export async function getSnapshot(id: string): Promise<Snapshot> {
  try {
    return await json<Snapshot>(await fetch(`${BASE}/api/audits/${id}`));
  } catch (apiErr) {
    const res = await fetch(`/snapshots/${id}.json`);
    if (res.ok && (res.headers.get("content-type") ?? "").includes("json")) return res.json();
    const msg = (apiErr as Error).message;
    throw new Error(/no such audit|404/i.test(msg) ? "missing" : msg);
  }
}
