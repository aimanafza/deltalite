import type { AuditStatus, Snapshot } from "./types";

const BASE = (import.meta.env.VITE_API_URL as string | undefined)?.replace(/\/$/, "") ?? "";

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
  return res.json() as Promise<T>;
}

export async function startAudit(url: string, brand: string, limit = 50): Promise<{ id: string }> {
  return json(await fetch(`${BASE}/api/audits`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ url, brand, limit }),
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
    throw apiErr;
  }
}
