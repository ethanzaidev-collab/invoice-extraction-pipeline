import { ArrowLeft, ChevronDown, ChevronUp, CircleCheck, Info, Pencil, Trash2 } from "lucide-react";
import { type FormEvent, createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { type Check, type Coding, type Detail, type Matched, type Me, type Summary, type Value, get, send } from "./api";
import { amount, plural, show, time } from "./format";
import { type Spot, Pages } from "./Pages";
import { Money, Pill, Sign, initials, waiting as inLine } from "./parts";
import { Sum } from "./Sum";
import { Whole } from "./Whole";

const HEADER = ["vendor_name", "invoice_number", "issue_date", "due_date", "po_number", "vendor_tax_id", "currency", "bank_account"];
const OPTIONAL = new Set(["vendor_tax_id", "due_date", "po_number", "bank_account", "discount", "shipping"]);
const OPEN = ["needs_review", "high_risk", "duplicate"];
const KINDS: Record<string, string> = {
  invoice: "Invoice", credit_note: "Credit note", statement: "Statement of account", reminder: "Payment reminder", quote: "Quote or pro forma",
  order_confirmation: "Order confirmation", delivery_note: "Delivery note", other: "Something else",
};
const BOOKABLE = ["invoice", "credit_note"];

type Choose = (path: string) => void;
/** Which value somebody points at, and which values a passed check vouches for. */
const Desk = createContext<{ look: (path: string | null) => void; lit: string | null; proof: Map<string, string> }>({ look: () => undefined, lit: null, proof: new Map() });

/** The one figure a failed sum speaks about. Marking all its parts would hide it. */
const RESULT: Record<string, (path: string) => boolean> = {
  total: (path) => path === "total", lines_sum: (path) => path === "subtotal", tax_sum: (path) => path === "tax_total",
  tax_math: (path) => path.endsWith(".amount"), line_math: (path) => path.endsWith(".amount"), lines: () => false,
};
const blamed = (check: Check) => (["hidden_text", "text_differs"].includes(check.code) ? [...check.fields, "hidden.0"] : check.fields).filter(RESULT[check.code] ?? (() => true));

/** What stands beside a marked place on the page. */
function flag(check: Check, titles: Record<string, string>): string | undefined {
  if (check.equation && Number(check.equation.difference) !== 0) return `Adds up to ${amount(check.equation.result)}`;
  if (check.code === "bank_account") return "Not the account on file";
  if (check.code === "text_differs") return `The file says ${check.compare?.[0]?.[1] ?? "something else"}`;
  if (check.code === "einvoice_differs" && check.compare?.length) return `The data says ${check.compare[0]![1]}`;
  if (["evidence", "account_missing", "account_unsure", "large_amount"].includes(check.code)) return undefined;
  return titles[check.code];
}

const LETTER = 0.0115; // the width of a letter of a flag, as a share of the page

/** A flag stands beside its value. Where it would cover another one, it moves to the margin, and flags in the margin keep their distance. */
export function placed(spots: Spot[]): Spot[] {
  let last = -1;
  const holds = (a: Spot, b: Spot) => a.place.page === b.place.page && a.place.x0 <= b.place.x0 + 0.002 && a.place.y0 <= b.place.y0 + 0.002 && a.place.x1 >= b.place.x1 - 0.002 && a.place.y1 >= b.place.y1 - 0.002;
  // Two values can come from the same print, a subtotal and the base of a tax for one. The place is marked once.
  spots = spots.map((spot, i) => (spot.tone === "read" && spots.some((other, j) => i !== j && holds(other, spot) && (j < i || !holds(spot, other))) ? { ...spot, twice: true } : spot));
  // Two faults at one place: the worse one speaks, the other is told beside the page.
  const meet = (a: Spot, b: Spot) => a.place.page === b.place.page && a.place.x0 < b.place.x1 && b.place.x0 < a.place.x1 && a.place.y0 < b.place.y1 && b.place.y0 < a.place.y1;
  spots = spots.map((spot) => (spot.flag && spot.tone === "amber" && spots.some((other) => other.flag && other.tone === "red" && meet(spot, other)) ? { ...spot, flag: undefined } : spot));
  return [...spots].sort((a, b) => a.place.page - b.place.page || a.place.y0 - b.place.y0).map((spot) => {
    if (!spot.flag) return spot;
    const { x1, y0, y1, page } = spot.place;
    const end = x1 + 0.05 + spot.flag.length * LETTER;
    const covers = end > 0.97 || spots.some((other) => other.path !== spot.path && other.place.page === page && other.place.y0 < y1 + 0.008 && other.place.y1 > y0 - 0.008 && other.place.x0 > x1 && other.place.x0 < end);
    if (!covers) return spot;
    last = Math.max(page + (y0 + y1) / 2, last + 0.07);
    return { ...spot, margin: last - page };
  });
}

/** The first sentence says what is wrong, the rest what follows from it. A full stop after "Co." or inside a quotation ends nothing. */
export function headline(message: string): [string, string] {
  for (const stop of message.matchAll(/(?<!\b(?:Co|Inc|Ltd|Pte|No|Nr))\. (?=[A-Z])/g)) {
    const head = message.slice(0, stop.index + 1);
    if ((head.match(/"/g)?.length ?? 0) % 2 === 0) return [head, message.slice(stop.index + 2)];
  }
  return [message, ""];
}

export function Review({ id, me, rows = [], onChanged }: { id: number; me: Me; rows?: Summary[]; onChanged?: () => unknown }) {
  const [invoice, setInvoice] = useState<Detail | null>(null);
  const [problem, setProblem] = useState("");
  const [chosen, setChosen] = useState<string | null>(null);
  const [hover, setHover] = useState<string | null>(null);

  const load = useCallback(() => get<Detail>(`/api/invoices/${id}`).then(setInvoice, (error: Error) => setProblem(error.message)), [id]);
  useEffect(() => { void load(); }, [load]);
  const unread = invoice?.status === "received" || invoice?.status === "reading";
  useEffect(() => {
    if (!unread) return;
    const timer = setInterval(load, 900);
    return () => clearInterval(timer);
  }, [unread, load]);

  const run = (action: Promise<unknown>) => action.then(() => setProblem(""), (error: Error) => setProblem(error.message)).then(load).then(() => onChanged?.());

  const proof = useMemo(() => {
    const out = new Map<string, string>();
    for (const check of invoice?.checks ?? []) if (check.ok) for (const path of check.fields) if (!path.endsWith(".account")) out.set(path, [out.get(path), check.message].filter(Boolean).join(" "));
    for (const check of invoice?.checks ?? []) if (!check.ok) for (const path of check.fields) out.delete(path);
    return out;
  }, [invoice]);

  const spots = useMemo<Spot[]>(() => {
    if (!invoice?.extraction) return [];
    const tones = new Map<string, "amber" | "red">();
    const flags = new Map<string, string>();
    for (const check of [...invoice.checks].sort((a, b) => Number(b.level === "high") - Number(a.level === "high"))) {
      if (check.ok) continue;
      const paths = [...(check.places?.length ? ["against.0"] : []), ...blamed(check)];
      for (const path of paths) if (tones.get(path) !== "red") tones.set(path, check.level === "review" ? "amber" : "red");
      const [first, says] = [paths[0], flag(check, invoice.titles)];
      if (first && says && !flags.has(first)) flags.set(first, says);
    }
    const { fields, lines, taxes } = invoice.extraction;
    const table = (name: string, cells: Record<string, Value>[]) => cells.flatMap((row, i) => Object.entries(row).map(([k, x]): [string, Value] => [`${name}.${i}.${k}`, x]));
    const all: [string, Value][] = [...Object.entries(fields), ...table("lines", lines), ...table("taxes", taxes)];
    return placed([
      ...all.flatMap(([path, x]) => x.places.map((place, i): Spot => ({ path, label: invoice.labels[path] ?? path, place, tone: tones.get(path) ?? "read", flag: i === x.places.length - 1 ? (flags.get(path) ?? (x.status === "corrected" ? `Corrected to ${show(x.kind, x.value)}` : undefined)) : undefined }))),
      ...invoice.hidden.map((item, i): Spot => ({ path: `hidden.${i}`, label: item.text, place: item, tone: "red", flag: item.kind === "hidden" ? "Text nobody can see" : flags.get("hidden.0") })),
      ...invoice.checks.flatMap((check) => check.places ?? []).map((place, i): Spot => ({ path: "against.0", label: "The page says something else", place, tone: "red", flag: i === 0 ? flags.get("against.0") : undefined })),
    ]);
  }, [invoice]);
  const desk = useMemo(() => ({ look: setHover, lit: hover, proof }), [hover, proof]);

  if (!invoice) return <main className="page">{problem && <p className="problem" role="alert">{problem}</p>}</main>;
  const weight = { duplicate: 0, high: 1, review: 2 };
  const failed = invoice.checks.filter((check) => !check.ok).sort((a, b) => weight[a.level] - weight[b.level]);
  const good = invoice.checks.filter((check) => check.ok);
  const open = OPEN.includes(invoice.status);
  const editable = open && me.can.includes("edit");
  const change = (path: string, value: string) => run(send("PATCH", `/api/invoices/${id}`, { path, value, version: invoice.version }));
  const alter = (table: "lines" | "taxes", index: number | null) => run(send("POST", `/api/invoices/${id}/rows`, { table, index, version: invoice.version }));
  const { extraction } = invoice;
  const bookable = !extraction || BOOKABLE.includes(extraction.doc_type);
  const vendor = extraction?.fields.vendor_name?.value;
  const queue = inLine(rows);
  const place = queue.findIndex((row) => row.id === id);
  const [before, after] = [queue[place - 1], place < 0 ? queue[0] : queue[place + 1]];
  const shared = { invoice, chosen, editable, onChoose: setChosen, onChange: change };

  return (
    <Desk.Provider value={desk}>
      <main className="review">
        <header className="strip">
          <a className="icon" href={{ ready: "#/passed", approved: "#/passed", duplicate: "#/aside", rejected: "#/aside", split: "#/aside" }[invoice.status as string] ?? "#/"} aria-label="Back to the list" title="Back to the list"><ArrowLeft size={18} strokeWidth={1.9} /></a>
          <h1>{vendor ?? invoice.filename}</h1>
          <Pill status={invoice.status} />
          <span className="fill" />
          {place >= 0 && queue.length > 1 && (
            <nav className="pager" aria-label="Waiting invoices">
              <span>{place + 1} of {queue.length}</span>
              <a className={before ? "icon framed" : "icon framed off"} href={before ? `#/invoice/${before.id}` : undefined} aria-label="Previous" title="Previous"><ChevronUp size={17} strokeWidth={1.9} /></a>
              <a className={after ? "icon framed" : "icon framed off"} href={after ? `#/invoice/${after.id}` : undefined} aria-label="Next" title="Next"><ChevronDown size={17} strokeWidth={1.9} /></a>
            </nav>
          )}
          {["approved", "rejected"].includes(invoice.status) && place < 0 && after && <a className="button main" href={`#/invoice/${after.id}`}>Next one waiting</a>}
          {invoice.status === "failed" && me.can.includes("upload") && <button className="main" onClick={() => run(send("POST", `/api/invoices/${id}/retry`))}>Try again</button>}
          {open && me.can.includes("approve") && invoice.status !== "duplicate" && <Decide key={invoice.version} invoice={invoice} run={run} />}
          {["ready", "approved"].includes(invoice.status) && me.can.includes("take_back") && !invoice.held && <TakeBack key={invoice.version} invoice={invoice} run={run} />}
        </header>
        <Pages invoice={invoice} spots={spots} chosen={chosen} lit={hover} onChoose={setChosen} onHover={setHover} />
        <div className="panel">
          <section className="head">
            <span className="face square">{invoice.parts.length || initials(vendor ?? "") || "?"}</span>
            <div><h2>{vendor ?? (invoice.parts.length ? "Invoices in one file" : "No vendor found")}</h2><p>{[extraction?.fields.invoice_number?.value, invoice.part].filter(Boolean).join(", ") || invoice.ref}</p></div>
            {bookable && extraction?.fields.total?.value && <p className="big"><Money value={extraction.fields.total.value} currency={extraction.fields.currency?.value} /></p>}
          </section>
          {problem && <p className="problem" role="alert">{problem}</p>}
          <Standing invoice={invoice} me={me} open={open} />
          {failed.length > 0 && <ul className="alerts" aria-label="Checks that failed">{failed.map((check, i) => <Alert key={i} check={check} title={invoice.titles[check.code] ?? ""} spots={spots} editable={editable} onChoose={setChosen} />)}</ul>}
          {invoice.parts.length > 0 && (
            <ul className="parts">{invoice.parts.map((part) => <li key={part.id}><a href={`#/invoice/${part.id}`}><span><b>{part.vendor ?? "Not read yet"}</b><small>{part.part}{part.number && `, ${part.number}`}</small></span><Pill status={part.status} /></a></li>)}</ul>
          )}
          {extraction && invoice.status !== "split" && (
            <>
              <dl className="facts">
                {HEADER.map((name) => {
                  const x = extraction.fields[name];
                  return x && (bookable || x.value !== null) && <Fact key={name} path={name} label={invoice.labels[name] ?? name} x={x} chosen={chosen === name} editable={editable} onChoose={setChosen} onChange={change} />;
                })}
                <div>
                  <dt>Read as</dt>
                  <dd>{editable ? (
                    <select aria-label="Type of document" value={extraction.doc_type} onChange={(e) => change("doc_type", e.target.value)}>
                      {Object.entries(KINDS).map(([kind, name]) => <option key={kind} value={kind}>{name}</option>)}
                    </select>
                  ) : <span className="cell text">{KINDS[extraction.doc_type] ?? extraction.doc_type}</span>}</dd>
                </div>
              </dl>
              {invoice.matching && invoice.status !== "duplicate" && <Order number={invoice.po_number} rows={invoice.matching} />}
              {bookable && <Lines {...shared} onRows={alter} />}
              {bookable && <Totals {...shared} onRows={alter} />}
            </>
          )}
          {good.length > 0 && (
            <details className="good">
              <summary><CircleCheck size={18} strokeWidth={2} aria-hidden="true" />{failed.length ? `${good.length} of ${good.length + failed.length} checks passed` : `All ${good.length} checks passed`}</summary>
              <ul>{good.map((check, i) => <li key={i}>{check.message}{check.equation && <Sum equation={check.equation} />}</li>)}</ul>
            </details>
          )}
          {invoice.edits.length > 0 && (
            <section>
              <h3>Changes</h3>
              <ul className="edits">{invoice.edits.map((edit, i) => <li key={i}>{edit.field} from <b>{edit.old ?? "nothing"}</b> to <b>{edit.new ?? "nothing"}</b><small>{edit.user}, {time(edit.at)}</small></li>)}</ul>
            </section>
          )}
          <footer>
            <p>{invoice.ref}, file {invoice.filename}, uploaded by {invoice.uploaded_by}, {time(invoice.created_at)}.{invoice.extractor && ` Values from ${invoice.extractor}`}{invoice.usage?.input_tokens ? `, ${amount(String(invoice.usage.input_tokens))} tokens read and ${amount(String(invoice.usage.output_tokens ?? 0))} written` : ""}{invoice.extractor && "."}
              {invoice.exports.map((item) => ` ${item.target === "ledger" ? `In the ledger as ${item.remote_id}` : `In a ${item.target.toUpperCase()} file`}, ${time(item.at)}.`)}</p>
            {me.can.includes("delete") && !invoice.held && !unread && <Erase id={id} what={invoice.status === "split" ? "file" : "invoice"} onProblem={setProblem} onDone={onChanged} />}
          </footer>
        </div>
      </main>
    </Desk.Provider>
  );
}

/** Where the invoice stands, when the checks alone do not say it. */
function Standing({ invoice, me, open }: { invoice: Detail; me: Me; open: boolean }) {
  const says: React.ReactNode[] = [];
  const note = invoice.decision_note ? ` “${invoice.decision_note}”` : "";
  if (invoice.status === "approved") says.push(`Approved by ${invoice.decided_by}, ${time(invoice.decided_at)}.${note}`);
  if (invoice.status === "rejected") says.push(`Rejected by ${invoice.decided_by}, ${time(invoice.decided_at)}.${note}`);
  if (invoice.ledger_said) says.push(<b>The ledger did not take this invoice. {invoice.ledger_said}</b>);
  if (invoice.ledger_said && me.can.includes("take_back")) says.push("Put the setup right and send to the ledger again, or take the invoice back to correct or reject it.");
  if (invoice.status === "received" || invoice.status === "reading") says.push("This file is being read.");
  if (invoice.status === "failed") says.push(`This file could not be read. ${invoice.reason ?? ""}`);
  if (invoice.status === "split") says.push("This file held several invoices. Each of them went its own way.");
  if (invoice.status === "duplicate") says.push("It will not be booked again.");
  if (invoice.parent) says.push(<>This is {invoice.part} of the file received as <a href={`#/invoice/${invoice.parent.id}`}>{invoice.parent.ref}</a>.</>);
  if (!invoice.parent && invoice.part) says.push(`This was ${invoice.part} of a file that has been deleted.`);
  if (open && invoice.obstacle && invoice.status !== "duplicate") says.push(<b>{invoice.obstacle}</b>);
  if (open && !me.can.includes("approve")) says.push("A reviewer or manager decides about this invoice.");
  return says.length ? <div className="standing"><Info size={17} strokeWidth={1.9} aria-hidden="true" /><div>{says.map((text, i) => <p key={i}>{text}</p>)}</div></div> : null;
}

function Alert({ check, title, spots, editable, onChoose }: { check: Check; title: string; spots: Spot[]; editable: boolean; onChoose: Choose }) {
  const { look } = useContext(Desk);
  const target = [...(check.places?.length ? ["against.0"] : []), ...blamed(check), ...check.fields].find((path) => spots.some((spot) => spot.path === path)); // a missing value has no place to show
  const line = check.fields.find((path) => path.endsWith(".account"))?.split(".")[1];
  const [head, rest] = headline(check.message);
  const plain = (text: string) => text.replace(/\W/g, "").toLowerCase();
  const name = title || head.replace(/\.$/, "");
  const text = check.compare?.length || plain(head) === plain(name) ? rest : check.message;
  return (
    <li className={`alert ${check.level === "review" ? "amber" : "red"}`} onMouseEnter={() => look(target ?? null)} onMouseLeave={() => look(null)}>
      <h3><Sign code={check.code} tone={check.level === "review" ? "amber" : "red"} />{name}</h3>
      {check.compare && check.compare.length > 0 && <dl className="compare">{check.compare.map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}</dl>}
      {text && <p><Whole text={text} /></p>}
      {check.equation && <Sum equation={check.equation} />}
      {target && <button className="link" onClick={() => onChoose(target)}>Show on the page</button>}
      {editable && line && <button className="link" onClick={() => document.querySelector<HTMLElement>(`[data-account="${line}"]`)?.focus()}>Choose an account</button>}
    </li>
  );
}

interface CellProps { path: string; x: Value; chosen: boolean; editable: boolean; onChoose: Choose; onChange: (path: string, value: string) => void }

/** One value. Pointing at it lights its place on the page, choosing it keeps the light on, and choosing it again opens it for correction. */
function Cell({ path, x, chosen, editable, onChoose, onChange, label }: CellProps & { label: string }) {
  const { look, lit } = useContext(Desk);
  const [text, setText] = useState<string | null>(null);
  const needed = !OPTIONAL.has(path);
  const save = (event: FormEvent) => { event.preventDefault(); if (text !== null) onChange(path, text); setText(null); };
  if (text !== null) {
    return (
      <form className="correct" onSubmit={save}>
        <input autoFocus aria-label={`${label}, corrected`} value={text} onChange={(e) => setText(e.target.value)} onKeyDown={(e) => e.key === "Escape" && setText(null)} />
        <button className="main">Save</button>
      </form>
    );
  }
  return (
    <button className={`cell ${x.kind} ${x.status}${chosen ? " chosen" : lit === path ? " lit" : ""}`} aria-pressed={chosen} title={x.note || (x.raw ? `Printed as “${x.raw}”` : undefined)}
      onMouseEnter={() => look(x.places.length ? path : null)} onMouseLeave={() => look(null)} onClick={() => (chosen && editable ? setText(x.value ?? "") : onChoose(path))}>
      {show(x.kind, x.value) || (needed ? "not found" : "none")}
      {chosen && editable && <Pencil size={13} strokeWidth={2.2} aria-hidden="true" />}
    </button>
  );
}

/** Stands after a value that a check vouches for. A value without it was read, and no rule covers it. */
function Proven({ path }: { path: string }) {
  const why = useContext(Desk).proof.get(path);
  return why ? <span className="proven" title={why}><CircleCheck size={15} strokeWidth={2.1} aria-hidden="true" /></span> : null;
}

function Fact(props: CellProps & { label: string }) {
  const { x, path, label, chosen, editable } = props;
  return (
    <div className={path}>
      <dt>{label}{chosen && editable && <i>click again to correct</i>}</dt>
      <dd><Cell {...props} />{x.value !== null && <Proven path={path} />}{["unconfirmed", "doubtful", "corrected"].includes(x.status) && <span className="note">{x.note}</span>}</dd>
    </div>
  );
}

interface BlockProps { invoice: Detail; chosen: string | null; editable: boolean; onChoose: Choose; onChange: (path: string, value: string) => void; onRows: (table: "lines" | "taxes", index: number | null) => void }

function Lines({ invoice, chosen, editable, onChoose, onChange, onRows }: BlockProps) {
  const lines = invoice.extraction!.lines;
  const add = editable && <button className="link" onClick={() => onRows("lines", null)}>Add a line</button>;
  if (!lines.length) return add ? <p>No line items were found. {add}</p> : null;
  const taxed = lines.some((line) => line.tax_rate?.value);
  const columns = ["description", "quantity", "unit_price", ...(taxed ? ["tax_rate"] : []), "amount"];
  const names: Record<string, string> = { description: "Lines", quantity: "Qty", unit_price: "Price", tax_rate: "Tax", amount: "Amount" };
  return (
    <section>
      <table className="lines">
        <thead><tr>{columns.map((c) => <th key={c} className={c === "description" ? undefined : "num"}>{names[c]}</th>)}<th className="mark" aria-label="Recalculated" /></tr></thead>
        <tbody>
          {lines.map((line, i) => (
            <tr key={i}>
              {columns.map((c) => {
                const path = `lines.${i}.${c}`;
                return (
                  <td key={c} className={c === "description" ? undefined : "num"}>
                    <Cell path={path} label={invoice.labels[path] ?? path} x={line[c]!} chosen={chosen === path} editable={editable} onChoose={onChoose} onChange={onChange} />
                    {c === "description" && invoice.coding[i] && <Account line={i} code={invoice.coding[i]} accounts={invoice.accounts} editable={editable} onChange={onChange} />}
                  </td>
                );
              })}
              <td className="mark"><Proven path={`lines.${i}.amount`} />{editable && <button className="remove" aria-label={`Remove line ${i + 1}`} title="Remove this line" onClick={() => onRows("lines", i)}><Trash2 size={14} strokeWidth={1.9} aria-hidden="true" /></button>}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {add && <p className="under">{add}</p>}
    </section>
  );
}

/** The ledger account of a line. A guess and a gap are marked, a known account stays quiet. */
function Account({ line, code, accounts, editable, onChange }: { line: number; code: Coding; accounts: Detail["accounts"]; editable: boolean; onChange: (path: string, value: string) => void }) {
  const state = code.account === null ? "gap" : code.sure ? "known" : "guess";
  const name = (number: string) => `${number} ${accounts.find((a) => a.number === number)?.name ?? ""}`;
  if (!editable) return <span className={`booked ${state}`} title={code.why}>{code.account ? name(code.account) : "no account"}</span>;
  return (
    <span className={`booked ${state}`}>
      <select data-account={line} aria-label={`Account of line ${line + 1}`} title={code.why} value={code.account ?? ""} onChange={(e) => onChange(`lines.${line}.account`, e.target.value)}>
        {code.account === null && <option value="" disabled>Choose an account</option>}
        {accounts.map((a) => <option key={a.number} value={a.number}>{a.number} {a.name}</option>)}
      </select>
      {state === "guess" && <button className="link" onClick={() => onChange(`lines.${line}.account`, code.account!)}>That is right</button>}
    </span>
  );
}

/** Ordered, received, billed before and now, side by side. */
function Order({ number, rows }: { number: string | null; rows: Matched[] }) {
  const here = rows.filter((row) => row.billed !== "0" || !row.ok);
  const rest = rows.length - here.length;
  return (
    <section>
      <h3>Purchase order {number}</h3>
      <table className="lines order">
        <thead><tr><th>Item</th><th className="num">Ordered</th><th className="num">Received</th><th className="num">Before</th><th className="num">Now</th></tr></thead>
        <tbody>{here.map((row, i) => (
          <tr key={i} className={row.ok ? undefined : "off"}>
            <td>{row.item}</td><td className="num">{amount(row.ordered)}</td><td className="num">{row.received === null ? "service" : amount(row.received)}</td><td className="num">{amount(row.before)}</td><td className="num">{amount(row.billed)}</td>
          </tr>
        ))}</tbody>
      </table>
      {rest > 0 && <p className="quiet under">{plural(rest, "more item")} of this order {rest === 1 ? "is" : "are"} not on this invoice.</p>}
    </section>
  );
}

function Totals({ invoice, chosen, editable, onChoose, onChange, onRows }: BlockProps) {
  const { fields, taxes } = invoice.extraction!;
  const wrong = invoice.checks.find((check) => check.code === "total" && !check.ok);
  const cell = (path: string, label: string, x: Value) => <Cell path={path} label={label} x={x} chosen={chosen === path} editable={editable} onChoose={onChoose} onChange={onChange} />;
  const row = (path: string, label: string, x: Value | undefined, sign: string) =>
    x && (x.value !== null || editable || x.status === "unconfirmed" || ["subtotal", "total"].includes(path)) && (
      <tr key={path} className={path === "total" ? "grand" : undefined}>
        <th>{label}</th><td className="num">{x.value !== null && sign}{cell(path, label, x)}</td><td className="mark">{x.value !== null && <Proven path={path} />}</td>
      </tr>
    );
  return (
    <table className="totals">
      <tbody>
        {row("subtotal", "Subtotal", fields.subtotal, "")}
        {row("discount", "Discount", fields.discount, "− ")}
        {row("shipping", "Shipping", fields.shipping, "")}
        {taxes.map((tax, i) => (
          <tr key={i}>
            <th>Tax {cell(`taxes.${i}.rate`, `Tax ${i + 1} rate`, tax.rate!)}</th>
            <td className="num">{cell(`taxes.${i}.amount`, `Tax ${i + 1} amount`, tax.amount!)}</td>
            <td className="mark"><Proven path={`taxes.${i}.amount`} />{editable && <button className="remove" aria-label={`Remove tax ${i + 1}`} title="Remove this tax" onClick={() => onRows("taxes", i)}><Trash2 size={14} strokeWidth={1.9} aria-hidden="true" /></button>}</td>
          </tr>
        ))}
        {editable && taxes.length < 4 && <tr><th colSpan={3}><button className="link" onClick={() => onRows("taxes", null)}>Add a tax rate</button></th></tr>}
        {row("total", "Total", fields.total, "")}
        {wrong?.equation && <tr className="off"><th>Adds up to</th><td className="num">{amount(wrong.equation.result)}</td><td /></tr>}
      </tbody>
    </table>
  );
}

function Decide({ invoice, run }: { invoice: Detail; run: (action: Promise<unknown>) => Promise<unknown> }) {
  const [asking, setAsking] = useState<"approve" | "reject" | null>(null);
  const [note, setNote] = useState("");
  const kind = invoice.extraction?.doc_type ?? "invoice";
  const decide = (what: string, why: string) => run(send("POST", `/api/invoices/${invoice.id}/${what}`, { note: why, version: invoice.version }));
  if (!BOOKABLE.includes(kind)) return <button className="main" onClick={() => decide("reject", `Not an invoice: ${(KINDS[kind] ?? kind).toLowerCase()}`)}>Set aside</button>;
  const needs = invoice.needs_reason;
  const least = asking === "reject" ? 3 : 10;
  return (
    <div className="decide">
      <button aria-expanded={asking === "reject"} onClick={() => setAsking(asking === "reject" ? null : "reject")}>Reject</button>
      {!invoice.obstacle && <button className="main" aria-expanded={needs ? asking === "approve" : undefined} onClick={() => (needs ? setAsking(asking === "approve" ? null : "approve") : void decide("approve", ""))}>{needs ? "Approve with a reason" : "Approve"}</button>}
      {asking && (
        <form className="ask" onKeyDown={(e) => e.key === "Escape" && setAsking(null)} onSubmit={(event) => { event.preventDefault(); void decide(asking, note); }}>
          <label>{asking === "approve" ? "Why is this invoice all right?" : "Why is this invoice not all right?"}
            <textarea autoFocus rows={3} value={note} onChange={(e) => setNote(e.target.value)} placeholder={asking === "approve" ? "For example: called the vendor on the number we have on file" : ""} />
          </label>
          <div><button type="button" onClick={() => setAsking(null)}>Cancel</button><button className="main" disabled={note.trim().length < least}>{asking === "approve" ? "Approve anyway" : "Reject this invoice"}</button></div>
        </form>
      )}
    </div>
  );
}

/** Opens an accepted invoice again. Offered only while neither the ledger nor a file has it. */
function TakeBack({ invoice, run }: { invoice: Detail; run: (action: Promise<unknown>) => Promise<unknown> }) {
  const [asking, setAsking] = useState(false);
  const [note, setNote] = useState("");
  return (
    <div className="decide">
      <button aria-expanded={asking} onClick={() => setAsking(!asking)}>Take back</button>
      {asking && (
        <form className="ask" onKeyDown={(e) => e.key === "Escape" && setAsking(false)} onSubmit={(event) => { event.preventDefault(); void run(send("POST", `/api/invoices/${invoice.id}/take-back`, { note, version: invoice.version })); }}>
          <label>Why is this invoice taken back?
            <textarea autoFocus rows={3} value={note} onChange={(e) => setNote(e.target.value)} placeholder="For example: the vendor sent a corrected invoice" />
          </label>
          <p>It waits for a person again and is not sent to the ledger until somebody approves it.</p>
          <div><button type="button" onClick={() => setAsking(false)}>Cancel</button><button className="main" disabled={note.trim().length < 10}>Take it back</button></div>
        </form>
      )}
    </div>
  );
}

function Erase({ id, what, onProblem, onDone }: { id: number; what: string; onProblem: (text: string) => void; onDone?: () => unknown }) {
  const [sure, setSure] = useState(false);
  if (!sure) return <button className="link" onClick={() => setSure(true)}>Delete this {what}</button>;
  return (
    <div className="erase"><p>This removes the file, the page pictures and everything read from them.</p>
      <button onClick={() => send("DELETE", `/api/invoices/${id}`).then(() => { onDone?.(); window.location.hash = "#/"; }, (error: Error) => onProblem(error.message))}>Delete for good</button>
      <button className="link" onClick={() => setSure(false)}>Keep it</button></div>
  );
}
