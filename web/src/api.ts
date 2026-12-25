export type Status = "received" | "reading" | "ready" | "needs_review" | "high_risk" | "duplicate" | "failed" | "approved" | "rejected" | "split";

export interface Me { email: string; name: string; role: string; can: string[] }
export interface DemoUser { email: string; name: string; role: string }
export interface Summary {
  id: number; ref: string; filename: string; created_at: string; status: Status; vendor: string | null; number: string | null; issue_date: string | null; due_date: string | null;
  total: string | null; currency: string | null; doc_type: string | null; reason: string | null; open_checks: number; scanned: boolean; exported: string[]; refused?: boolean; part: string | null;
  issue: { code: string; title: string; detail: string } | null;
}
export interface Coding { account: string | null; sure: boolean; why: string; by: string | null }
export interface Matched { item: string; ordered: string; received: string | null; before: string; billed: string; ok: boolean }
export interface Place { page: number; x0: number; y0: number; x1: number; y1: number }
export interface Value { kind: string; value: string | null; raw: string; places: Place[]; status: "confirmed" | "doubtful" | "unconfirmed" | "missing" | "corrected"; note: string }
export interface Equation { parts: [string, string][]; result: string; printed: string; difference: string }
export interface Check { code: string; ok: boolean; message: string; level: "review" | "high" | "duplicate"; fields: string[]; equation: Equation | null; compare?: [string, string][]; places?: Place[] }
export interface Page { number: number; width: number; height: number; source: string; rotation: number; skew: number }
export interface Hidden extends Place { kind: "hidden" | "mismatch"; text: string; reason: string }
export interface Detail extends Summary {
  version: number; uploaded_by: string; extractor: string | null; usage: { input_tokens?: number; output_tokens?: number; seconds?: number } | null; decided_by: string | null; decided_at: string | null; decision_note: string | null;
  pages: Page[]; hidden: Hidden[]; checks: Check[]; titles: Record<string, string>; labels: Record<string, string>;
  extraction: { doc_type: string; fields: Record<string, Value>; lines: Record<string, Value>[]; taxes: Record<string, Value>[] } | null;
  edits: { at: string; user: string; field: string; old: string | null; new: string | null }[];
  exports: { target: string; at: string; remote_id: string | null }[];
  coding: Coding[]; accounts: { number: string; name: string }[]; matching: Matched[] | null; po_number: string | null;
  parent: { id: number; ref: string } | null; parts: Summary[]; obstacle: string | null; needs_reason: boolean;
  /** What the ledger said when it did not take the invoice, and why an accepted invoice cannot be opened again. Null when neither applies. */
  ledger_said: string | null; held: string | null;
}
export interface EarlierFile { id: number; target: "csv" | "json"; at: string; by: string; invoices: number }
export interface Figures {
  checked: number; in_progress: number; passed: number; approved: number; rejected: number; waiting: number; duplicates: number; failed: number;
  reasons: { code: string; text: string; count: number }[]; oldest_waiting: string | null; seconds_to_check: number | null; minutes_to_decide: number | null;
  lines: number; lines_sure: number; lines_chosen: number;
}
export interface Demo { extractor: string; offline: boolean; plan: boolean; masks: string[]; ledger: string; buyer: string; users: DemoUser[] }
export interface LogEntry { id: number; at: string; user: string; action: string; invoice: string | null; result: Status | null; says: string }

export class ApiError extends Error {
  constructor(message: string, readonly status: number) { super(message); }
}

async function call(method: string, path: string, body?: unknown): Promise<Response> {
  let answer: Response;
  try {
    answer = await fetch(path, {
      method,
      headers: { "X-Requested-With": "invoicepipe", ...(body !== undefined && !(body instanceof FormData) ? { "Content-Type": "application/json" } : {}) },
      body: body === undefined ? undefined : body instanceof FormData ? body : JSON.stringify(body),
    });
  } catch {
    throw new ApiError("The server does not answer. Check that it is running, then try again.", 0);
  }
  if (!answer.ok) {
    const data = await answer.json().catch(() => null);
    throw new ApiError(typeof data?.error === "string" ? data.error : "The server could not do this.", answer.status);
  }
  return answer;
}

export const get = async <T>(path: string): Promise<T> => (await call("GET", path)).json();
export const send = async <T>(method: string, path: string, body?: unknown): Promise<T> => (await call(method, path, body)).json();

export async function upload(file: File): Promise<number> {
  const form = new FormData();
  form.append("file", file);
  return ((await (await call("POST", "/api/invoices", form)).json()) as { id: number }).id;
}

/** Download a file export. Returns how many invoices it holds; nothing is saved when there are none. */
export async function download(target: "csv" | "json", again?: number): Promise<number> {
  const answer = await call("POST", again === undefined ? `/api/exports/${target}` : `/api/exports/files/${again}`);
  const count = Number(answer.headers.get("X-Invoice-Count") ?? 0);
  if (count > 0) {
    const link = document.createElement("a");
    link.href = URL.createObjectURL(await answer.blob());
    link.download = `invoices.${target}`;
    link.click();
    URL.revokeObjectURL(link.href);
  }
  return count;
}
