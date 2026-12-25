import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { Detail, Me, Value } from "./api";
import { amount, day, show } from "./format";
import { Results } from "./Results";
import { Review } from "./Review";
import { Sum } from "./Sum";

afterEach(cleanup);
beforeEach(() => { Element.prototype.scrollIntoView = vi.fn(); vi.stubGlobal("CSS", { escape: (x: string) => x }); });

test("amounts are grouped without going through a float", () => {
  expect(amount("1234567.50")).toBe("1,234,567.50");
  expect(amount("-59.30")).toBe("−59.30");
  expect(amount("90071992547409931.01")).toBe("90,071,992,547,409,931.01");
  expect(amount("12.5000")).toBe("12.5000");
  expect(amount("<b>1</b>")).toBe("<b>1</b>");
  expect(amount(null)).toBe("");
});

test("dates name the month", () => {
  expect(day("2026-11-04")).toBe("4 Nov 2026");
  expect(show("account", "XX88TEST00000000003003")).toBe("XX88 TEST 0000 0000 0030 03");
});

test("a sum that does not work shows both results and the gap", () => {
  render(<Sum equation={{ parts: [["", "1240.00"], ["+", "99.20"]], result: "1339.20", printed: "1393.20", difference: "54.00" }} />);
  expect(screen.getByText("1,339.20")).toBeTruthy();
  expect(screen.getByText("1,393.20")).toBeTruthy();
  expect(screen.getByText(/54\.00 more/)).toBeTruthy();
});

const value = (kind: string, text: string | null, extra: Partial<Value> = {}): Value => ({
  kind, value: text, raw: text ?? "", places: text ? [{ page: 0, x0: 0.1, y0: 0.1, x1: 0.2, y1: 0.12 }] : [], status: text ? "confirmed" : "missing", note: "", ...extra,
});
const EVIL = '<img src=x onerror="alert(1)"> [a](javascript:alert(1))';
const detail = (extra: Partial<Detail> = {}): Detail => ({
  id: 1, ref: "R-0001", filename: EVIL, created_at: "2026-12-22T10:00:00+00:00", status: "needs_review", vendor: EVIL, number: "1", issue_date: null, total: "10.00", currency: "USD",
  doc_type: "invoice", reason: null, open_checks: 1, scanned: false, exported: [], version: 4, uploaded_by: "Cora", extractor: "offline rules", usage: null, decided_by: null, decided_at: null, decision_note: null,
  pages: [{ number: 0, width: 600, height: 800, source: "text", rotation: 0, skew: 0 }], hidden: [], labels: {}, edits: [], exports: [],
  checks: [{ code: "total", ok: false, message: EVIL, level: "review", fields: ["total"], equation: null }],
  extraction: { doc_type: "invoice", lines: [], taxes: [], fields: { vendor_name: value("text", EVIL), invoice_number: value("id", "1"), subtotal: value("money", "9.00"), total: value("money", "10.00"), currency: value("currency", "USD") } },
  ...extra,
});
const manager: Me = { email: "m", name: "Mara", role: "manager", can: ["view", "edit", "approve", "approve_high_risk", "delete"] };

function serve(first: Detail) {
  const calls: { method: string; path: string; body: unknown }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (path: string, options: { method: string; body?: string }) => {
    if (options.method !== "GET") calls.push({ method: options.method, path, body: options.body && JSON.parse(options.body) });
    return new Response(JSON.stringify(options.method === "GET" ? first : { ok: true }), { status: 200 });
  }));
  return calls;
}

test("text from a document is shown as text", async () => {
  serve(detail());
  const { container } = render(<Review id={1} me={manager} />);
  expect((await screen.findAllByText(EVIL, { exact: false })).length).toBeGreaterThan(1);
  expect(container.querySelectorAll("img[onerror], a[href^='javascript']").length).toBe(0);
  expect(container.querySelectorAll("img").length).toBe(1); // the page itself
});

test("choosing a value marks its place, choosing it again corrects it", async () => {
  const calls = serve(detail());
  const { container } = render(<Review id={1} me={manager} />);
  const total = await screen.findByRole("button", { name: "10.00" });
  await userEvent.click(total);
  expect(container.querySelector("rect.chosen")?.getAttribute("data-path")).toBe("total");
  await userEvent.click(screen.getByRole("button", { name: /10\.00/ }));
  await userEvent.clear(screen.getByRole("textbox", { name: /corrected/ }));
  await userEvent.type(screen.getByRole("textbox", { name: /corrected/ }), "9.00{Enter}");
  expect(calls).toEqual([{ method: "PATCH", path: "/api/invoices/1", body: { path: "total", value: "9.00", version: 4 } }]);
});

test("approving against a failed check needs a reason", async () => {
  const calls = serve(detail());
  render(<Review id={1} me={manager} />);
  const approve = await screen.findByRole("button", { name: "Approve anyway" });
  expect((approve as HTMLButtonElement).disabled).toBe(true);
  await userEvent.type(screen.getByRole("textbox"), "Agreed with the vendor");
  await userEvent.click(approve);
  expect(calls[0]).toEqual({ method: "POST", path: "/api/invoices/1/approve", body: { note: "Agreed with the vendor", version: 4 } });
});

test("a line can be added and removed", async () => {
  const calls = serve(detail({ extraction: { ...detail().extraction!, lines: [{ description: value("text", "Oak board"), quantity: value("quantity", "1"), unit_price: value("money", "9.00"), tax_rate: value("rate", null), amount: value("money", "9.00") }] } }));
  render(<Review id={1} me={manager} />);
  await userEvent.click(await screen.findByRole("button", { name: "Remove line 1" }));
  await userEvent.click(screen.getByRole("button", { name: "Add a line" }));
  expect(calls.map((call) => call.body)).toEqual([{ table: "lines", index: 0, version: 4 }, { table: "lines", index: null, version: 4 }]);
});

test("a fault offers to show its place only when there is one", async () => {
  const fault = (field: string, message: string) => ({ code: "x", ok: false, message, level: "review" as const, fields: [field], equation: null });
  const missing = { ...value("date", null), status: "missing" as const, places: [] };
  serve(detail({ extraction: { ...detail().extraction!, fields: { ...detail().extraction!.fields, due_date: missing } }, checks: [fault("total", "The total is odd."), fault("due_date", "There is no due date.")] }));
  render(<Review id={1} me={manager} />);
  expect((await screen.findByText(/The total is odd/)).textContent).toContain("Show on the page");
  expect(screen.getByText(/There is no due date/).textContent).not.toContain("Show on the page");
});

test("a reviewer is not offered to accept a high-risk invoice", async () => {
  serve(detail({ status: "high_risk", checks: [{ code: "bank_account", ok: false, message: "changed", level: "high", fields: [], equation: null }] }));
  render(<Review id={1} me={{ ...manager, role: "reviewer", can: ["view", "edit", "approve"] }} />);
  expect(await screen.findByText(/Only a manager/)).toBeTruthy();
  expect(screen.queryByRole("button", { name: /Approve/ })).toBeNull();
});

test("the accuracy page says so when nothing was measured, and marks what got through", async () => {
  vi.stubGlobal("fetch", async () => new Response("null", { headers: { "Content-Type": "application/json" } }));
  const { unmount } = render(<Results />);
  expect(await screen.findByText(/Not measured yet/)).toBeTruthy();
  unmount();
  const report = {
    model: "a model", date: "2026-12-24", split: "test", invoices: 180, groups: ["known", "new"], fields: { Total: { known: { right: 100, of: 100 }, new: { right: 79, of: 80 } } },
    passed: 90, passed_wrong: 0, clean: 130, clean_to_person: 40, planted: { "Wrong sums": { right: 7, of: 8 } }, led_astray: { right: 10, of: 10 },
  };
  vi.stubGlobal("fetch", async () => new Response(JSON.stringify({ reports: [report] }), { headers: { "Content-Type": "application/json" } }));
  render(<Results />);
  expect((await screen.findByText("7 / 8")).className).toBe("missed");
  expect(screen.getByText("79 / 80").className).toBe("short");
  expect(screen.getByText("100 / 100").className).toBe("full");
});
