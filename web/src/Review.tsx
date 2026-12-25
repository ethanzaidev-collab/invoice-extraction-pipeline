import { type FormEvent, createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { type Check, type Coding, type Detail, type Matched, type Me, type Value, get, send } from "./api";
import { amount, plural, show, time } from "./format";
import { Ringed, Tick } from "./marks";
import { type Spot, Pages } from "./Pages";
import { Sum } from "./Sum";
import { Thread } from "./Thread";
import { Whole } from "./Whole";

const HEADER = ["vendor_name", "invoice_number", "issue_date", "due_date", "po_number", "bank_account", "vendor_tax_id", "currency"];
const OPTIONAL = new Set(["vendor_tax_id", "due_date", "po_number", "bank_account", "discount", "shipping"]);
const OPEN = ["needs_review", "high_risk", "duplicate"];
const STANDS: Record<string, string> = {
  received: "Waiting to be read.", reading: "Being read.", ready: "Passed every check. No person was needed.", needs_review: "A person has to look at this.",
  high_risk: "Decide this one on its own, not in passing.", duplicate: "Already received. It will not be booked again.", failed: "This file could not be read.",
  split: "This file held several invoices. Each of them went its own way.",
};
const KINDS: Record<string, string> = {
  invoice: "Invoice", credit_note: "Credit note", statement: "Statement of account", reminder: "Payment reminder", quote: "Quote or pro forma",
  order_confirmation: "Order confirmation", delivery_note: "Delivery note", other: "Something else",
};
const BOOKABLE = ["invoice", "credit_note"];

type Choose = (path: string) => void;

/** What somebody is looking at: a place on the page, and the words beside it that the thread leads to. */
interface Look { path: string; anchor: string }
const Desk = createContext<{ look: (at: Look | null) => void; proof: Map<string, string> }>({ look: () => undefined, proof: new Map() });

/** The one figure a failed sum speaks about. Ringing all its parts would hide it. */
const RESULT: Record<string, (path: string) => boolean> = {
  total: (path) => path === "total", lines_sum: (path) => path === "subtotal", tax_sum: (path) => path === "tax_total",
  tax_math: (path) => path.endsWith(".amount"), line_math: (path) => path.endsWith(".amount"), lines: () => false,
};

export function Review({ id, me }: { id: number; me: Me }) {
  const [invoice, setInvoice] = useState<Detail | null>(null);
  const [problem, setProblem] = useState("");
  const [pinned, setPinned] = useState<Look | null>(null);
  const [hover, setHover] = useState<Look | null>(null);
  const chosen = pinned?.path ?? null;
  const setChosen = useCallback((path: string) => setPinned({ path, anchor: path }), []);

  const load = useCallback(() => get<Detail>(`/api/invoices/${id}`).then(setInvoice, (error: Error) => setProblem(error.message)), [id]);
  useEffect(() => { void load(); }, [load]);
  const waiting = invoice?.status === "received" || invoice?.status === "reading";
  useEffect(() => {
    if (!waiting) return;
    const timer = setInterval(load, 900);
    return () => clearInterval(timer);
  }, [waiting, load]);

  const run = (action: Promise<unknown>) => action.then(() => setProblem(""), (error: Error) => setProblem(error.message)).then(load);

  /** Which values a passed check vouches for, and what it says. */
  const proof = useMemo(() => {
    const out = new Map<string, string>();
    for (const check of invoice?.checks ?? []) if (check.ok) for (const path of check.fields) if (!path.endsWith(".account")) out.set(path, [out.get(path), check.message].filter(Boolean).join(" "));
    for (const check of invoice?.checks ?? []) if (!check.ok) for (const path of check.fields) out.delete(path);
    return out;
  }, [invoice]);

  const spots = useMemo<Spot[]>(() => {
    if (!invoice?.extraction) return [];
    const blamed = new Map<string, "review" | "high">();
    for (const check of invoice.checks) {
      if (check.ok) continue;
      for (const path of check.fields.filter(RESULT[check.code] ?? (() => true))) if (blamed.get(path) !== "high") blamed.set(path, check.level === "high" ? "high" : "review");
    }
    const { fields, lines, taxes } = invoice.extraction;
    const row = (table: string, rows: Record<string, Value>[]) => rows.flatMap((cells, i) => Object.entries(cells).map(([k, x]): [string, Value] => [`${table}.${i}.${k}`, x]));
    const all: [string, Value][] = [...Object.entries(fields), ...row("lines", lines), ...row("taxes", taxes)];
    // "1.794,30 €": where the sign stands apart behind the amount, the tick keeps clear of it.
    const sign = (path: string, x: Value) => x.kind === "money" && !path.startsWith("lines.") && fields.currency?.value === "EUR" && !x.raw.includes("€");
    // The tax total and a single tax are often the same words. One mark is enough.
    const said = new Set<string>();
    const mark = (path: string, x: Value): Spot["mark"] => {
      if (blamed.has(path)) return blamed.get(path)!;
      const words = JSON.stringify(x.places);
      if (x.status === "corrected") return "none"; // what was proven is the correction, not what the page says
      if (!proof.has(path) || /\.(quantity|unit_price|rate|tax_rate|base|description)$/.test(path) || said.has(words)) return "none";
      said.add(words);
      return "tick";
    };
    return [
      ...all.flatMap(([path, x]) => { const m = mark(path, x); return x.places.map((place, i) => ({ path, label: invoice.labels[path] ?? path, place, mark: m, last: i === x.places.length - 1, clear: sign(path, x) ? 1 : 0 })); }),
      ...invoice.hidden.map((item, i): Spot => ({ path: `hidden.${i}`, label: item.text, place: item, mark: "high", last: true })),
    ];
  }, [invoice, proof]);
  const desk = useMemo(() => ({ look: setHover, proof }), [proof]);

  if (!invoice) return <main className="inbox"><p className="problem" role="alert">{problem}</p></main>;
  const weight = { duplicate: 0, high: 1, review: 2 };
  const failed = invoice.checks.filter((check) => !check.ok).sort((a, b) => weight[a.level] - weight[b.level]);
  const passed = invoice.checks.filter((check) => check.ok);
  const open = OPEN.includes(invoice.status);
  const editable = open && me.can.includes("edit");
  const change = (path: string, value: string) => run(send("PATCH", `/api/invoices/${id}`, { path, value, version: invoice.version }));
  const rows = (table: "lines" | "taxes", index: number | null) => run(send("POST", `/api/invoices/${id}/rows`, { table, index, version: invoice.version }));
  const { extraction } = invoice;
  const bookable = !extraction || BOOKABLE.includes(extraction.doc_type);

  const look = hover ?? pinned;
  const total = extraction?.fields.total?.value;
  return (
    <Desk.Provider value={desk}>
    <main className="review">
      <Pages invoice={invoice} spots={spots} chosen={chosen} lit={hover?.path ?? null} onChoose={setChosen} onHover={(path) => setHover(path ? { path, anchor: path } : null)} />
      <div className="side">
        <div className="scroll">
        <header>
          <a className="back" href="#/">All invoices</a>
          <div className="title">
            <h1>{extraction?.fields.vendor_name?.value ?? invoice.filename}</h1>
            {bookable && total && <p className="sumtotal">{amount(total)} <span>{extraction?.fields.currency?.value}</span></p>}
          </div>
          <p className={`stands ${invoice.status}`}>
            {invoice.status === "high_risk" && <Ringed>High risk</Ringed>}
            {invoice.status === "ready" && <Tick />}
            {invoice.status === "approved" && <><Tick />{`Approved by ${invoice.decided_by}, ${time(invoice.decided_at)}. ${invoice.decision_note ? `“${invoice.decision_note}”` : ""}`}</>}
            {invoice.status === "rejected" && `Rejected by ${invoice.decided_by}, ${time(invoice.decided_at)}. “${invoice.decision_note}”`}
            {STANDS[invoice.status]} {invoice.status === "failed" && invoice.reason}
          </p>
          {invoice.parent && <p className="none">This is {invoice.part} of the file received as <a href={`#/invoice/${invoice.parent.id}`}>{invoice.parent.ref}</a>.</p>}
          {!invoice.parent && invoice.part && <p className="none">This was {invoice.part} of a file that has been deleted.</p>}
        </header>
        {problem && <p className="problem" role="alert">{problem}</p>}
        {failed.length > 0 && (
          <section aria-label="Checks that failed">
            <ul className="faults">{failed.map((check, i) => <Fault key={i} index={i} check={check} spots={spots} onPin={setPinned} />)}</ul>
          </section>
        )}
        {invoice.parts.length > 0 && (
          <ul className="parts">{invoice.parts.map((part) => <li key={part.id}><a href={`#/invoice/${part.id}`}>{part.vendor ?? "Not read yet"}</a> {part.part}{part.number && `, ${part.number}`}</li>)}</ul>
        )}
        {extraction && invoice.status !== "split" && (
          <>
            <section>
              <dl className="fields">
                {HEADER.map((name) => {
                  const x = extraction.fields[name];
                  return x && (bookable || x.value !== null) && <Row key={name} path={name} label={invoice.labels[name] ?? name} x={x} chosen={chosen === name} editable={editable} onChoose={setChosen} onChange={change} />;
                })}
                <div className="field">
                  <dt>Read as</dt>
                  <dd>{editable ? (
                    <select className="pick" aria-label="Type of document" value={extraction.doc_type} onChange={(e) => change("doc_type", e.target.value)}>
                      {Object.entries(KINDS).map(([kind, name]) => <option key={kind} value={kind}>{name}</option>)}
                    </select>
                  ) : <span className="cell text">{KINDS[extraction.doc_type] ?? extraction.doc_type}</span>}</dd>
                </div>
              </dl>
            </section>
            {invoice.matching && <Order number={invoice.po_number} rows={invoice.matching} />}
            {bookable && <Lines invoice={invoice} chosen={chosen} editable={editable} onChoose={setChosen} onChange={change} onRows={rows} />}
            {bookable && <Totals invoice={invoice} chosen={chosen} editable={editable} onChoose={setChosen} onChange={change} onRows={rows} />}
          </>
        )}
        {invoice.status === "failed" && me.can.includes("upload") && <p><button className="act" onClick={() => run(send("POST", `/api/invoices/${id}/retry`))}>Try again</button></p>}
        {open && !me.can.includes("approve") && <p className="none">A reviewer or manager decides about this invoice.</p>}
        {passed.length > 0 && (
          <details className="passed">
            <summary>{plural(passed.length, "check")} passed</summary>
            <ul>{passed.map((check, i) => <li key={i}><Tick /><div>{check.message}{check.equation && <Sum equation={check.equation} />}</div></li>)}</ul>
          </details>
        )}
        {invoice.edits.length > 0 && (
          <section>
            <h2>Changes</h2>
            <ul className="edits">{invoice.edits.map((edit, i) => <li key={i}>{edit.user}, {time(edit.at)}: {edit.field} from <b>{edit.old ?? "nothing"}</b> to <b>{edit.new ?? "nothing"}</b></li>)}</ul>
          </section>
        )}
        <footer>
          <p>{invoice.ref}, file {invoice.filename}, uploaded by {invoice.uploaded_by}, {time(invoice.created_at)}. Values found by {invoice.extractor ?? "nobody yet"}{invoice.usage?.input_tokens ? `, ${amount(String(invoice.usage.input_tokens))} tokens read and ${amount(String(invoice.usage.output_tokens ?? 0))} written` : ""}.
            {invoice.exports.map((item) => ` ${item.target === "ledger" ? `In the ledger as ${item.remote_id}` : `In a ${item.target.toUpperCase()} file`}, ${time(item.at)}.`)}</p>
          {me.can.includes("delete") && !invoice.exports.some((item) => item.target === "ledger") && !waiting && <Erase id={id} what={invoice.status === "split" ? "file" : "invoice"} onProblem={setProblem} />}
        </footer>
        </div>
        {open && me.can.includes("approve") && invoice.status !== "duplicate" && <Decide key={invoice.version} invoice={invoice} failed={failed} run={run} />}
      </div>
      <Thread path={look?.path ?? null} anchor={look?.anchor ?? null} />
    </main>
    </Desk.Provider>
  );
}

/** The first sentence says what is wrong, the rest what follows from it. A full stop after "Co." or inside a quotation ends nothing. */
export function headline(message: string): [string, string] {
  for (const stop of message.matchAll(/(?<!\b(?:Co|Inc|Ltd|Pte|No|Nr))\. (?=[A-Z])/g)) {
    const head = message.slice(0, stop.index + 1);
    if ((head.match(/"/g)?.length ?? 0) % 2 === 0) return [head, message.slice(stop.index + 2)];
  }
  return [message, ""];
}


function Fault({ check, index, spots, onPin }: { check: Check; index: number; spots: Spot[]; onPin: (at: Look) => void }) {
  const { look } = useContext(Desk);
  const about = ["hidden_text", "text_differs"].includes(check.code) ? [...check.fields, "hidden.0"] : check.fields;
  const first = about.filter(RESULT[check.code] ?? (() => true));
  const target = [...first, ...about].find((path) => spots.some((spot) => spot.path === path)); // a missing value has no place to show
  const [head, rest] = headline(check.message);
  const at = target ? { path: target, anchor: `fault-${index}` } : null;
  return (
    <li className={`fault-${check.level}`} data-anchor={`fault-${index}`} onMouseEnter={() => look(at)} onMouseLeave={() => look(null)}>
      <p className="says"><Whole text={head} /></p>
      {rest && <p><Whole text={rest} /></p>}
      {check.equation && <Sum equation={check.equation} />}
      {at && <button className="plain" onClick={() => onPin(at)}>Show on the page</button>}
    </li>
  );
}

interface CellProps { path: string; x: Value; chosen: boolean; editable: boolean; onChoose: Choose; onChange: (path: string, value: string) => void }

/** One value. Selecting it shows its place on the page; a second click opens it for correction. */
function Cell({ path, x, chosen, editable, onChoose, onChange, label }: CellProps & { label: string }) {
  const { look } = useContext(Desk);
  const [text, setText] = useState<string | null>(null);
  const needed = !OPTIONAL.has(path);
  const save = (event: FormEvent) => { event.preventDefault(); if (text !== null) onChange(path, text); setText(null); };
  if (text !== null) {
    return (
      <form className="correct" onSubmit={save}>
        <input autoFocus aria-label={`${label}, corrected`} value={text} onChange={(e) => setText(e.target.value)} onKeyDown={(e) => e.key === "Escape" && setText(null)} />
        <button>Save</button>
      </form>
    );
  }
  return (
    <button className={`cell ${x.kind} ${x.status}${chosen ? " chosen" : ""}`} data-anchor={path} aria-pressed={chosen} title={x.note || (x.raw ? `Printed as “${x.raw}”` : undefined)}
      onMouseEnter={() => look(x.places.length ? { path, anchor: path } : null)} onMouseLeave={() => look(null)}
      onClick={() => (chosen && editable ? setText(x.value ?? "") : onChoose(path))}>
      {show(x.kind, x.value) || (needed ? "not found" : "none")}
      {chosen && editable && <span className="hint">click to correct</span>}
    </button>
  );
}

/** A tick after a value that a check vouches for. Values without one were read, and no rule covers them. */
function Proven({ path }: { path: string }) {
  const why = useContext(Desk).proof.get(path);
  return why ? <Tick why={why} /> : null;
}

function Row(props: CellProps & { label: string }) {
  return (
    <div className={`field ${props.path}`}>
      <dt>{props.label}</dt>
      <dd><Cell {...props} />{props.x.value !== null && <Proven path={props.path} />}{["unconfirmed", "doubtful", "corrected"].includes(props.x.status) && <span className="note">{props.x.note}</span>}</dd>
    </div>
  );
}

interface BlockProps { invoice: Detail; chosen: string | null; editable: boolean; onChoose: Choose; onChange: (path: string, value: string) => void; onRows: (table: "lines" | "taxes", index: number | null) => void }

function Lines({ invoice, chosen, editable, onChoose, onChange, onRows }: BlockProps) {
  const lines = invoice.extraction!.lines;
  const add = editable && <button className="plain" onClick={() => onRows("lines", null)}>Add a line</button>;
  if (!lines.length) return add ? <p>No line items were found. {add}</p> : null;
  const taxed = lines.some((line) => line.tax_rate?.value);
  const columns = ["description", "quantity", "unit_price", ...(taxed ? ["tax_rate"] : []), "amount"];
  const names: Record<string, string> = { description: "Description", quantity: "Quantity", unit_price: "Price", tax_rate: "Tax", amount: "Amount" };
  return (
    <div>
    <table className="lines">
      <thead><tr>{columns.map((c) => <th key={c} className={c === "description" ? undefined : "num"}>{names[c]}</th>)}<th className="mark" aria-label="Recalculated" />{editable && <th aria-label="Remove" />}</tr></thead>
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
            <td className="mark"><Proven path={`lines.${i}.amount`} /></td>
            {editable && <td className="remove"><button className="plain" aria-label={`Remove line ${i + 1}`} title="Remove this line" onClick={() => onRows("lines", i)}>×</button></td>}
          </tr>
        ))}
      </tbody>
    </table>
    {add && <p className="under">{add}</p>}
    </div>
  );
}

/** The ledger account of a line. A guess and a gap are marked, a known account stays quiet. */
function Account({ line, code, accounts, editable, onChange }: { line: number; code: Coding; accounts: Detail["accounts"]; editable: boolean; onChange: (path: string, value: string) => void }) {
  const state = code.account === null ? "gap" : code.sure ? "known" : "guess";
  const name = (number: string) => `${number} ${accounts.find((a) => a.number === number)?.name ?? ""}`;
  if (!editable) return <span className={`booked ${state}`} title={code.why}>{code.account ? name(code.account) : "no account"}</span>;
  return (
    <span className={`booked ${state}`}>
      <select aria-label={`Account of line ${line + 1}`} title={code.why} value={code.account ?? ""} onChange={(e) => onChange(`lines.${line}.account`, e.target.value)}>
        {code.account === null && <option value="" disabled>Choose an account</option>}
        {accounts.map((a) => <option key={a.number} value={a.number}>{a.number} {a.name}</option>)}
      </select>
      {state === "guess" && <button className="plain" onClick={() => onChange(`lines.${line}.account`, code.account!)}>That is right</button>}
    </span>
  );
}

/** Ordered, received, billed before and now, side by side. */
function Order({ number, rows }: { number: string | null; rows: Matched[] }) {
  const here = rows.filter((row) => row.billed !== "0" || !row.ok);
  const rest = rows.length - here.length;
  return (
    <section>
      <h2>Purchase order {number}</h2>
      <table className="lines order">
        <thead><tr><th>Item</th><th className="num">Ordered</th><th className="num">Received</th><th className="num">Billed before</th><th className="num">Now</th></tr></thead>
        <tbody>{here.map((row, i) => (
          <tr key={i} className={row.ok ? undefined : "off"}>
            <td>{row.item}</td><td className="num">{amount(row.ordered)}</td><td className="num">{row.received === null ? "service" : amount(row.received)}</td><td className="num">{amount(row.before)}</td><td className="num">{amount(row.billed)}</td>
          </tr>
        ))}</tbody>
      </table>
      {rest > 0 && <p className="none under">{plural(rest, "more item")} of this order {rest === 1 ? "is" : "are"} not on this invoice.</p>}
    </section>
  );
}

function Totals({ invoice, chosen, editable, onChoose, onChange, onRows }: BlockProps) {
  const { fields, taxes } = invoice.extraction!;
  const wrong = invoice.checks.find((check) => check.code === "total" && !check.ok);
  const row = (path: string, label: string, x: Value | undefined, sign: string) =>
    x && (x.value !== null || editable || x.status === "unconfirmed" || ["subtotal", "total"].includes(path)) && (
      <tr key={path} className={path === "total" ? "grand" : undefined}>
        <th>{label}</th><td className="sign">{sign}</td>
        <td><Cell path={path} label={label} x={x} chosen={chosen === path} editable={editable} onChoose={onChoose} onChange={onChange} /></td>
        <td className="mark">{x.value !== null && <Proven path={path} />}</td>
      </tr>
    );
  return (
    <table className="totals">
      <tbody>
        {row("subtotal", "Subtotal", fields.subtotal, "")}
        {row("discount", "Discount", fields.discount, "−")}
        {row("shipping", "Shipping", fields.shipping, "+")}
        {taxes.map((tax, i) => (
          <tr key={i}>
            <th>Tax <Cell path={`taxes.${i}.rate`} label={`Tax ${i + 1} rate`} x={tax.rate!} chosen={chosen === `taxes.${i}.rate`} editable={editable} onChoose={onChoose} onChange={onChange} /></th>
            <td className="sign">+</td>
            <td><Cell path={`taxes.${i}.amount`} label={`Tax ${i + 1} amount`} x={tax.amount!} chosen={chosen === `taxes.${i}.amount`} editable={editable} onChoose={onChoose} onChange={onChange} /></td>
            <td className="mark"><Proven path={`taxes.${i}.amount`} /></td>
            {editable && <td className="remove"><button className="plain" aria-label={`Remove tax ${i + 1}`} title="Remove this tax" onClick={() => onRows("taxes", i)}>×</button></td>}
          </tr>
        ))}
        {editable && taxes.length < 4 && <tr><th><button className="plain" onClick={() => onRows("taxes", null)}>Add a tax rate</button></th></tr>}
        {row("total", `Total in ${fields.currency?.value ?? "?"}`, fields.total, "")}
        {wrong?.equation && <tr className="off"><th>Adds up to</th><td /><td><span className="cell">{amount(wrong.equation.result)}</span></td></tr>}
      </tbody>
    </table>
  );
}

function Decide({ invoice, failed, run }: { invoice: Detail; failed: Check[]; run: (action: Promise<unknown>) => Promise<unknown> }) {
  const [note, setNote] = useState("");
  const kind = invoice.extraction?.doc_type ?? "invoice";
  const decide = (what: string, why: string) => run(send("POST", `/api/invoices/${invoice.id}/${what}`, { note: why, version: invoice.version }));
  if (!BOOKABLE.includes(kind)) {
    return <section className="decide"><p className="none">Nothing will be booked.</p><button className="act" onClick={() => decide("reject", `Not an invoice: ${(KINDS[kind] ?? kind).toLowerCase()}`)}>Set aside</button></section>;
  }
  const high = failed.some((check) => check.level === "high");
  const asks = invoice.needs_reason;
  return (
    <section className="decide">
      {invoice.obstacle && <p className="obstacle">{invoice.obstacle}</p>}
      <label>{invoice.obstacle ? "Why is this invoice not all right?" : asks ? "Why is this invoice all right, or why not?" : "Note (optional)"}
        <textarea rows={1} value={note} onChange={(e) => setNote(e.target.value)} placeholder={high && !invoice.obstacle ? "For example: called the vendor" : ""} />
      </label>
      {!invoice.obstacle && <button className="act" disabled={asks && note.trim().length < 10} onClick={() => decide("approve", note)}>{asks ? "Approve anyway" : "Approve"}</button>}
      <button disabled={note.trim().length < 3} onClick={() => decide("reject", note)}>Reject</button>
    </section>
  );
}

function Erase({ id, what, onProblem }: { id: number; what: string; onProblem: (text: string) => void }) {
  const [sure, setSure] = useState(false);
  if (!sure) return <button className="plain" onClick={() => setSure(true)}>Delete this {what}</button>;
  return (
    <p>This removes the file, the page pictures and everything read from them.{" "}
      <button onClick={() => send("DELETE", `/api/invoices/${id}`).then(() => { window.location.hash = "#/"; }, (error: Error) => onProblem(error.message))}>Delete for good</button>{" "}
      <button className="plain" onClick={() => setSure(false)}>Keep it</button></p>
  );
}
