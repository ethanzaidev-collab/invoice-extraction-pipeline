import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { Detail, Me, Status, Summary, Value } from "./api";
import { amount, day, show } from "./format";
import { Figures } from "./Figures";
import { Inbox } from "./Inbox";
import { Log } from "./Log";
import { Results } from "./Results";
import type { Spot } from "./Pages";
import { Review, headline, placed } from "./Review";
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
  id: 1, ref: "R-0001", filename: EVIL, created_at: "2026-12-22T10:00:00+00:00", status: "needs_review", vendor: EVIL, number: "1", issue_date: null, due_date: null, total: "10.00", currency: "USD",
  doc_type: "invoice", reason: null, open_checks: 1, scanned: false, exported: [], version: 4, uploaded_by: "Cora", extractor: "offline rules", usage: null, decided_by: null, decided_at: null, decision_note: null,
  pages: [{ number: 0, width: 600, height: 800, source: "text", rotation: 0, skew: 0 }], hidden: [], titles: {}, issue: null, labels: {}, edits: [], exports: [],
  part: null, coding: [], accounts: ACCOUNTS, matching: null, po_number: null, parent: null, parts: [], obstacle: null, needs_reason: true, ledger_said: null, held: null,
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
  expect(container.querySelector(".box.chosen")?.getAttribute("data-path")).toBe("total");
  await userEvent.click(screen.getByRole("button", { name: /10\.00/ }));
  await userEvent.clear(screen.getByRole("textbox", { name: /corrected/ }));
  await userEvent.type(screen.getByRole("textbox", { name: /corrected/ }), "9.00{Enter}");
  expect(calls).toEqual([{ method: "PATCH", path: "/api/invoices/1", body: { path: "total", value: "9.00", version: 4 } }]);
});

test("approving against a failed check needs a reason", async () => {
  const calls = serve(detail());
  render(<Review id={1} me={manager} />);
  await userEvent.click(await screen.findByRole("button", { name: "Approve with a reason" }));
  const approve = screen.getByRole("button", { name: "Approve anyway" }) as HTMLButtonElement;
  expect(approve.disabled).toBe(true);
  await userEvent.type(screen.getByRole("textbox", { name: /all right/ }), "Agreed with the vendor");
  expect(approve.disabled).toBe(false);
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
  await userEvent.click(screen.getByRole("button", { name: "Reject" }));
  await userEvent.type(screen.getByRole("textbox"), "Not ours");
  await userEvent.click(screen.getByRole("button", { name: "Reject this invoice" }));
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
  expect(container.querySelectorAll(".stats div")).toHaveLength(4);
  expect(screen.getByText(/38 of 40 lines/, { selector: "dd" })).toBeTruthy();
});

test("the accuracy page says so when nothing was measured, and marks what got through", async () => {
  vi.stubGlobal("fetch", async () => new Response("null", { headers: { "Content-Type": "application/json" } }));
  const { unmount } = render(<Results />);
  expect(await screen.findByText(/Not measured yet/)).toBeTruthy();
  unmount();
  const report = {
    model: "a model", date: "2026-12-24", split: "test", invoices: 180, groups: ["known", "new"], fields: { Total: { known: { right: 100, of: 100 }, new: { right: 79, of: 80 } }, Lines: { known: { right: 1289, of: 1318 } } },
    passed: 90, passed_wrong: 0, clean: 130, clean_to_person: 40, planted: { "Wrong sums": { right: 7, of: 8 } }, led_astray: { right: 10, of: 10 },
  };
  vi.stubGlobal("fetch", async () => new Response(JSON.stringify({ reports: [report] }), { headers: { "Content-Type": "application/json" } }));
  render(<Results />);
  expect((await screen.findByText("7 / 8")).className).toBe("missed");
  expect(screen.getByText("79 / 80").className).toBe("short");
  expect(screen.getByText("1,289 / 1,318").className).toBe("short");
  expect(screen.getByText("100 / 100").className).toBe("full");
});

test("a check mark stands only where a check passed, a warning only where one failed", async () => {
  const check = (code: string, ok: boolean, fields: string[], level: "review" | "high" = "review") => ({ code, ok, message: `${code} says so.`, level, fields, equation: null });
  serve(detail({ titles: { total: "It does not add up" }, checks: [check("vendor", true, ["vendor_name"]), check("total", false, ["subtotal", "total"]), check("lines_sum", true, ["subtotal"]), check("evidence", true, [])] }));
  const { container } = render(<Review id={1} me={manager} />);
  await screen.findByText("total says so.");
  const marked = (tone: string) => [...container.querySelectorAll(`.box.${tone}`)].map((x) => x.getAttribute("data-path"));
  expect(marked("amber")).toEqual(["total"]); // the figure the sum is about, not every part of it
  expect(marked("red")).toEqual([]);
  expect(marked("read")).toEqual(["vendor_name", "invoice_number", "subtotal", "currency"]);
  expect([...container.querySelectorAll(".proven")].map((x) => x.getAttribute("title"))).toEqual(["vendor says so."]);
  expect(container.querySelector(".flag")?.textContent).toBe("It does not add up");
});

test("a changed account is shown next to the known one", async () => {
  const x = detail();
  x.extraction!.fields.bank_account = value("account", "XX20FAKE25210218523889");
  const message = "The bank account is not the one on file, which ends in 8008. Call the vendor.";
  serve({ ...x, titles: { bank_account: "Another bank account" }, checks: [{ code: "bank_account", ok: false, message, level: "high", fields: ["bank_account"], equation: null, compare: [["On this invoice", "XX20 … 3889"], ["On file", "ends in 8008"]] }] });
  const { container } = render(<Review id={1} me={manager} />);
  const alert = (await screen.findByText("Another bank account")).closest("li")!;
  expect(alert.className).toContain("red");
  expect([...alert.querySelectorAll(".compare div")].map((pair) => pair.textContent)).toEqual(["On this invoiceXX20 … 3889", "On fileends in 8008"]);
  expect(alert.textContent).toContain("Call the vendor.");
  expect(container.querySelector(".flag.red")?.textContent).toBe("Not the account on file");
});

const row = (id: number, status: Status, extra: Partial<Summary> = {}): Summary => ({
  id, ref: `R-000${id}`, filename: `${id}.pdf`, created_at: "", status, vendor: `Vendor ${id}`, number: `N-${id}`, issue_date: "2026-11-04", due_date: "2026-12-04", total: "1234.50", currency: "USD", doc_type: "invoice",
  reason: "It is odd.", open_checks: 1, scanned: false, exported: [], part: null, issue: { code: "total", title: "Does not add up", detail: "It is odd." }, ...extra,
});

test("the dangerous ones stand first, and the list can be searched and narrowed", async () => {
  const rows = [row(4, "needs_review"), row(3, "ready"), row(2, "high_risk", { total: "99.00" }), row(1, "duplicate")];
  const { container } = render(<Inbox me={manager} rows={rows} view="open" reload={async () => undefined} />);
  const names = () => [...container.querySelectorAll(".rows .who b")].map((x) => x.textContent);
  expect(names()).toEqual(["Vendor 2", "Vendor 4"]);
  await userEvent.type(screen.getByRole("searchbox"), "1,234 vendor");
  expect(names()).toEqual(["Vendor 4"]);
  await userEvent.clear(screen.getByRole("searchbox"));
  await userEvent.click(screen.getByRole("button", { name: /High risk/ }));
  expect(names()).toEqual(["Vendor 2"]);
  await userEvent.type(screen.getByRole("searchbox"), "nobody");
  expect(screen.getByText(/Nothing here matches/)).toBeTruthy();
});

test("the arrows go through the waiting invoices in the order of the list", async () => {
  serve(detail({ id: 1 }));
  render(<Review id={1} me={manager} rows={[row(9, "needs_review"), row(5, "high_risk"), row(1, "needs_review")]} />);
  expect(await screen.findByText("3 of 3")).toBeTruthy();
  expect(screen.getByRole("link", { name: "Previous" }).getAttribute("href")).toBe("#/invoice/9");
  expect(screen.queryByRole("link", { name: "Next" })).toBeNull(); // nothing comes after it
});

test("pointing at a value or a fault lights its place", async () => {
  serve(detail({ checks: [{ code: "x", ok: false, message: "The total is odd.", level: "review", fields: ["total"], equation: null }] }));
  const { container } = render(<Review id={1} me={manager} />);
  const lit = () => container.querySelector(".box.lit")?.getAttribute("data-path");
  await userEvent.hover((await screen.findByText("The total is odd")).closest("li")!);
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

test("a flag that would cover another value moves to the margin, and two of them keep apart", () => {
  const spot = (path: string, x0: number, x1: number, y: number, flag?: string): Spot => ({ path, label: path, place: { page: 0, x0, x1, y0: y, y1: y + 0.015 }, tone: "amber", flag });
  const [account, quantity, price, total] = placed([spot("account", 0.1, 0.4, 0.1, "Not on file"), spot("quantity", 0.5, 0.52, 0.4, "More than ordered"), spot("price", 0.6, 0.7, 0.4), spot("total", 0.85, 0.95, 0.43, "Adds up to 5.00")]);
  expect(account!.margin).toBeUndefined();
  expect(price!.margin).toBeUndefined();
  expect(quantity!.margin).toBeCloseTo(0.4075);
  expect(total!.margin).toBeCloseTo(0.4775);
  const worse = placed([spot("total", 0.8, 0.9, 0.4, "Adds up to 5.00"), { ...spot("hidden.0", 0.81, 0.9, 0.401, "The file says 9.00"), tone: "red" }]);
  expect(worse.map((x) => x.flag)).toEqual([undefined, "The file says 9.00"]);
});

test("the page tells what a person made of its print, and what the data says against it", async () => {
  const x = detail();
  const place = (y0: number) => ({ page: 0, x0: 0.1, y0, x1: 0.4, y1: y0 + 0.02 });
  x.extraction!.fields.total = { ...value("money", "12.00", { status: "corrected" }), places: [place(0.5)] };
  serve({ ...x, titles: { einvoice_differs: "The data differs" }, checks: [{ code: "einvoice_differs", ok: false, message: "It differs.", level: "high", fields: ["bank_account"], equation: null, compare: [["In the data", "XX78 … 0555"], ["On the page", "XX63 … 5005"]], places: [place(0.8)] }] });
  const { container } = render(<Review id={1} me={manager} />);
  await screen.findByText("The data differs");
  expect(container.querySelector(".flag.read")?.textContent).toBe("Corrected to 12.00");
  expect(container.querySelector(".flag.red")?.textContent).toBe("The data says XX78 … 0555");
  await userEvent.click(screen.getByRole("button", { name: "Show on the page" }));
  expect(container.querySelector(".box.chosen")?.getAttribute("data-path")).toBe("against.0");
});

test("the log is told in words", async () => {
  const entries = [{ id: 2, at: "", user: "system", action: "checked", invoice: "R-0001", result: "high_risk", says: EVIL }, { id: 1, at: "", user: "m", action: "signed in", invoice: null, result: null, says: "" }];
  vi.stubGlobal("fetch", async () => new Response(JSON.stringify({ problem: null, entries })));
  const { container } = render(<Log />);
  expect((await screen.findByText("High risk")).className).toBe("pill red");
  expect(screen.getByText("Signed in")).toBeTruthy();
  expect(container.querySelector("img")).toBeNull();
});

test("a corrected invoice that nothing is wrong with is not called rejected", () => {
  render(<Inbox me={manager} rows={[row(1, "needs_review", { issue: null, reason: null, open_checks: 0 })]} view="open" reload={async () => undefined} />);
  expect(screen.getByText("Corrected, waits for approval")).toBeTruthy();
  expect(screen.queryByText("Rejected")).toBeNull();
});

test("an accepted invoice can be taken back with a reason, unless the ledger or a file has it", async () => {
  const boss: Me = { ...manager, can: [...manager.can, "take_back"] };
  const calls = serve(detail({ status: "approved", checks: [], ledger_said: "QuickBooks takes numbers of up to 21 characters." }));
  const { unmount } = render(<Review id={1} me={boss} />);
  expect(await screen.findByText(/The ledger did not take this invoice. QuickBooks takes numbers/)).toBeTruthy();
  await userEvent.click(screen.getByRole("button", { name: "Take back" }));
  const take = screen.getByRole("button", { name: "Take it back" }) as HTMLButtonElement;
  expect(take.disabled).toBe(true);
  await userEvent.type(screen.getByRole("textbox", { name: /taken back/ }), "The vendor sent a new one");
  await userEvent.click(take);
  expect(calls[0]).toEqual({ method: "POST", path: "/api/invoices/1/take-back", body: { note: "The vendor sent a new one", version: 4 } });
  unmount();

  serve(detail({ status: "approved", checks: [], held: "This invoice was sent to the ledger and has to be kept. Correct it there." }));
  render(<Review id={1} me={boss} />);
  await screen.findByText(/R-0001, file/);
  expect(screen.queryByRole("button", { name: "Take back" })).toBeNull();
  expect(screen.queryByRole("button", { name: /Delete this/ })).toBeNull();
  cleanup();

  serve(detail({ status: "approved", checks: [] }));
  render(<Review id={1} me={manager} />);
  await screen.findByText(/R-0001, file/);
  expect(screen.queryByRole("button", { name: "Take back" })).toBeNull(); // not everybody may
});

test("a file that was handed out can be saved again, and a refused bill is named in the list", async () => {
  const boss: Me = { ...manager, can: [...manager.can, "export"] };
  const asked: string[] = [];
  vi.stubGlobal("fetch", vi.fn(async (path: string, options: { method: string }) => {
    asked.push(`${options.method} ${path}`);
    if (path === "/api/exports/files" && options.method === "GET") return new Response(JSON.stringify([{ id: 7, target: "csv", at: "2026-12-22T10:00:00+00:00", by: "Mara", invoices: 2 }]), { status: 200 });
    return new Response("reference", { status: 200, headers: { "X-Invoice-Count": "2" } });
  }));
  URL.createObjectURL = vi.fn(() => "blob:x");
  HTMLAnchorElement.prototype.click = vi.fn(); // the saved file itself
  URL.revokeObjectURL = vi.fn();
  render(<Inbox me={boss} rows={[row(2, "ready", { issue: null, refused: true }), row(1, "approved", { issue: null, exported: ["ledger"] })]} view="passed" reload={async () => undefined} />);
  expect(screen.getByText("Not taken by the ledger")).toBeTruthy();
  expect(screen.getByText("In the ledger")).toBeTruthy();
  await userEvent.click(await screen.findByText("Earlier files"));
  expect(screen.getByText("CSV with 2 invoices")).toBeTruthy();
  await userEvent.click(screen.getByRole("button", { name: "Save it again" }));
  expect(asked).toContain("POST /api/exports/files/7");
  expect(await screen.findByText(/saved once more, with 2 invoices/)).toBeTruthy();
});
