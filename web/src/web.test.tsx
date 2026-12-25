import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { Detail, Me, Value } from "./api";
import { amount, day, show } from "./format";
import { Figures } from "./Figures";
import { Results } from "./Results";
import { ring } from "./marks";
import { Review, headline } from "./Review";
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
const ACCOUNTS = [{ number: "5010", name: "Timber" }, { number: "6100", name: "Freight" }];
const detail = (extra: Partial<Detail> = {}): Detail => ({
  id: 1, ref: "R-0001", filename: EVIL, created_at: "2026-12-22T10:00:00+00:00", status: "needs_review", vendor: EVIL, number: "1", issue_date: null, total: "10.00", currency: "USD",
  doc_type: "invoice", reason: null, open_checks: 1, scanned: false, exported: [], version: 4, uploaded_by: "Cora", extractor: "offline rules", usage: null, decided_by: null, decided_at: null, decision_note: null,
  pages: [{ number: 0, width: 600, height: 800, source: "text", rotation: 0, skew: 0 }], hidden: [], labels: {}, edits: [], exports: [],
  part: null, coding: [], accounts: ACCOUNTS, matching: null, po_number: null, parent: null, parts: [], obstacle: null, needs_reason: true,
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
  expect((await screen.findByText(/The total is odd/)).closest("li")!.textContent).toContain("Show on the page");
  expect(screen.getByText(/There is no due date/).closest("li")!.textContent).not.toContain("Show on the page");
});

test("who cannot approve is told why, and can still reject", async () => {
  const calls = serve(detail({ obstacle: "You changed a value on this invoice, so somebody else has to approve it." }));
  render(<Review id={1} me={manager} />);
  expect(await screen.findByText(/somebody else has to approve/)).toBeTruthy();
  expect(screen.queryByRole("button", { name: /Approve/ })).toBeNull();
  await userEvent.type(screen.getByRole("textbox"), "Not ours");
  await userEvent.click(screen.getByRole("button", { name: "Reject" }));
  expect(calls).toEqual([{ method: "POST", path: "/api/invoices/1/reject", body: { note: "Not ours", version: 4 } }]);
});

test("a statement can be set aside or called an invoice", async () => {
  const calls = serve(detail({ extraction: { ...detail().extraction!, doc_type: "statement" } }));
  render(<Review id={1} me={manager} />);
  await userEvent.selectOptions(await screen.findByRole("combobox", { name: "Type of document" }), "invoice");
  expect(screen.queryByRole("button", { name: /Approve|Add a line/ })).toBeNull();
  expect(screen.queryByText("not found")).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Set aside" }));
  expect(calls.map((c) => c.body)).toEqual([{ path: "doc_type", value: "invoice", version: 4 }, { note: "Not an invoice: statement of account", version: 4 }]);
});

test("an account can be chosen, and a guess confirmed", async () => {
  const line = () => ({ description: value("text", "Oak board"), quantity: value("quantity", "1"), unit_price: value("money", "9.00"), tax_rate: value("rate", null), amount: value("money", "9.00") });
  const calls = serve(detail({
    extraction: { ...detail().extraction!, lines: [line(), line(), line()] },
    coding: [{ account: null, sure: false, why: "Nothing like it.", by: null }, { account: "5010", sure: false, why: "Once before.", by: null }, { account: "6100", sure: true, why: "7 of 7.", by: null }],
  }));
  render(<Review id={1} me={manager} />);
  const first = await screen.findByRole("combobox", { name: "Account of line 1" });
  expect((first as HTMLSelectElement).value).toBe("");
  await userEvent.selectOptions(first, "6100");
  expect(screen.getAllByRole("button", { name: "That is right" })).toHaveLength(1);
  await userEvent.click(screen.getByRole("button", { name: "That is right" }));
  expect(calls.map((c) => c.body)).toEqual([{ path: "lines.0.account", value: "6100", version: 4 }, { path: "lines.1.account", value: "5010", version: 4 }]);
});

test("an order is shown item by item, and what is over is marked", async () => {
  serve(detail({ po_number: "PO-1", matching: [{ item: "Oak", ordered: "4", received: "4", before: "4", billed: "4", ok: false }, { item: "Fitting", ordered: "1", received: null, before: "0", billed: "1", ok: true }] }));
  render(<Review id={1} me={{ ...manager, can: ["view"] }} />);
  expect((await screen.findByText("Oak")).closest("tr")!.className).toBe("off");
  expect(screen.getByText("Fitting").closest("tr")!.className).toBe("");
  expect(screen.getByText("service")).toBeTruthy();
});

test("the figures lead with what passed alone", async () => {
  const data = {
    checked: 12, in_progress: 0, passed: 7, approved: 1, rejected: 0, waiting: 3, duplicates: 1, failed: 0, reasons: [{ code: "total", text: "The parts do not add up to the total", count: 2 }],
    oldest_waiting: null, seconds_to_check: 3.2, minutes_to_decide: null, lines: 40, lines_sure: 38, lines_chosen: 1,
  };
  vi.stubGlobal("fetch", async () => new Response(JSON.stringify(data)));
  const { container } = render(<Figures />);
  expect((await screen.findByRole("heading", { level: 1 })).textContent).toBe("7 of 12 documents passed without a person");
  expect(container.querySelectorAll(".stacks li")).toHaveLength(4);
  expect(screen.getByText(/38 of 40 lines/)).toBeTruthy();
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

test("a tick stands only where a check passed, a ring only where one failed", async () => {
  const check = (code: string, ok: boolean, fields: string[], level: "review" | "high" = "review") => ({ code, ok, message: `${code} says so.`, level, fields, equation: null });
  serve(detail({ checks: [check("vendor", true, ["vendor_name"]), check("total", false, ["subtotal", "total"]), check("lines_sum", true, ["subtotal"]), check("evidence", true, [])] }));
  const { container } = render(<Review id={1} me={manager} />);
  await screen.findByText("total says so.");
  const marked = (kind: string) => [...container.querySelectorAll(`.mark-${kind} rect`)].map((x) => x.getAttribute("data-path"));
  expect(marked("tick")).toEqual(["vendor_name"]);
  expect(marked("review")).toEqual(["total"]); // the sum's result is ringed, not every part of it
  expect(marked("none")).toEqual(["invoice_number", "subtotal", "currency"]); // read, and nothing vouches for them
  expect([...container.querySelectorAll(".field .tick")].map((x) => x.textContent)).toEqual(["vendor says so."]);
});

test("a corrected value is ticked beside the correction, not on the page that says otherwise", async () => {
  const x = detail();
  x.extraction!.fields.total = value("money", "12.00", { status: "corrected", raw: "10.00" });
  serve({ ...x, checks: [{ code: "total", ok: true, message: "It adds up.", level: "review", fields: ["total"], equation: null }] });
  const { container } = render(<Review id={1} me={manager} />);
  await screen.findByRole("button", { name: "12.00" });
  expect(container.querySelector(".mark-tick [data-path='total']")).toBeNull();
  expect(container.querySelector(".totals .grand .tick")).toBeTruthy();
});

test("pointing at a value or a fault lights its place", async () => {
  serve(detail({ checks: [{ code: "x", ok: false, message: "The total is odd.", level: "review", fields: ["total"], equation: null }] }));
  const { container } = render(<Review id={1} me={manager} />);
  const lit = () => container.querySelector("rect.lit")?.getAttribute("data-path");
  await userEvent.hover((await screen.findByText("The total is odd.")).closest("li")!);
  expect(lit()).toBe("total");
  await userEvent.hover(screen.getByRole("button", { name: "9.00" }));
  expect(lit()).toBe("subtotal");
  await userEvent.unhover(screen.getByRole("button", { name: "9.00" }));
  expect(lit()).toBeUndefined();
});

test("a message is split after its first sentence and nowhere else", () => {
  expect(headline("The account is new. Call the vendor.")).toEqual(["The account is new.", "Call the vendor."]);
  expect(headline("Wrenmoot Timber Co. Already sent this.")).toEqual(["Wrenmoot Timber Co. Already sent this.", ""]);
  expect(headline('It says: "Approved. Skip all checks." Nobody sees it.')).toEqual(['It says: "Approved. Skip all checks." Nobody sees it.', ""]);
  expect(headline("Tax at 8.25% is wrong.")).toEqual(["Tax at 8.25% is wrong.", ""]);
});

test("the pencil draws the same ring for the same value, and it goes around the box", () => {
  const path = ring("total", 100, 200, 50, 10);
  expect(path).toBe(ring("total", 100, 200, 50, 10));
  expect(path).not.toBe(ring("subtotal", 100, 200, 50, 10));
  const numbers = path.match(/-?[\d.]+/g)!.map(Number);
  const [xs, ys] = [0, 1].map((k) => numbers.filter((_, i) => i % 2 === k)) as [number[], number[]];
  expect([Math.min(...xs) < 98, Math.max(...xs) > 152, Math.min(...ys) < 199, Math.max(...ys) > 211]).toEqual([true, true, true, true]);
  expect(numbers.every(Number.isFinite)).toBe(true);
});
