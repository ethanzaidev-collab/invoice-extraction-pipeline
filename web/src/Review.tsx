import { type FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import { type Check, type Coding, type Detail, type Matched, type Me, type Value, get, send } from "./api";
import { amount, plural, show, time } from "./format";
import { type Spot, Pages } from "./Pages";
import { Sum } from "./Sum";

const HEADER = ["vendor_name", "vendor_tax_id", "invoice_number", "issue_date", "due_date", "po_number", "bank_account", "currency"];
const OPTIONAL = new Set(["vendor_tax_id", "due_date", "po_number", "bank_account", "discount", "shipping"]);
const OPEN = ["needs_review", "high_risk", "duplicate"];
const STANDS: Record<string, string> = {
  received: "Waiting to be read.", reading: "Being read.", ready: "Passed every check. No person was needed.", needs_review: "A person has to look at this.",
  high_risk: "High risk. Decide this one on its own, not in passing.", duplicate: "Already received. It will not be booked again.", failed: "This file could not be read.",
  split: "This file held several invoices. Each of them went its own way.",
};
const KINDS: Record<string, string> = {
  invoice: "Invoice", credit_note: "Credit note", statement: "Statement of account", reminder: "Payment reminder", quote: "Quote or pro forma",
  order_confirmation: "Order confirmation", delivery_note: "Delivery note", other: "Something else",
};
const BOOKABLE = ["invoice", "credit_note"];

type Choose = (path: string) => void;

export function Review({ id, me }: { id: number; me: Me }) {
  const [invoice, setInvoice] = useState<Detail | null>(null);
  const [problem, setProblem] = useState("");
  const [chosen, setChosen] = useState<string | null>(null);

  const load = useCallback(() => get<Detail>(`/api/invoices/${id}`).then(setInvoice, (error: Error) => setProblem(error.message)), [id]);
  useEffect(() => { void load(); }, [load]);
  const waiting = invoice?.status === "received" || invoice?.status === "reading";
  useEffect(() => {
    if (!waiting) return;
    const timer = setInterval(load, 900);
    return () => clearInterval(timer);
  }, [waiting, load]);

  const run = (action: Promise<unknown>) => action.then(() => setProblem(""), (error: Error) => setProblem(error.message)).then(load);

  const spots = useMemo<Spot[]>(() => {
    if (!invoice?.extraction) return [];
    const blamed = new Map<string, string>();
    for (const check of invoice.checks) if (!check.ok) for (const path of check.fields) if (blamed.get(path) !== "high") blamed.set(path, check.level === "high" ? "high" : "review");
    const { fields, lines, taxes } = invoice.extraction;
    const all: [string, Value][] = [
      ...Object.entries(fields), ...lines.flatMap((row, i) => Object.entries(row).map(([k, x]): [string, Value] => [`lines.${i}.${k}`, x])),
      ...taxes.flatMap((row, i) => Object.entries(row).map(([k, x]): [string, Value] => [`taxes.${i}.${k}`, x])),
    ];
    return [
      ...all.flatMap(([path, x]) => x.places.map((place) => ({ path, label: invoice.labels[path] ?? path, place, tone: blamed.get(path) ?? "good" }))),
      ...invoice.hidden.map((item, i) => ({ path: `hidden.${i}`, label: item.text, place: item, tone: "high" })),
    ];
  }, [invoice]);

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

  return (
    <main className="review">
      <Pages invoice={invoice} spots={spots} chosen={chosen} onChoose={setChosen} />
      <div className="sheet-side">
        <header>
          <a href="#/">Back to all invoices</a>
          <h1>{extraction?.fields.vendor_name?.value ?? invoice.filename}</h1>
          <p className={`stands ${invoice.status}`}>
            {invoice.status === "approved" && `Approved by ${invoice.decided_by}, ${time(invoice.decided_at)}. ${invoice.decision_note ? `“${invoice.decision_note}”` : ""}`}
            {invoice.status === "rejected" && `Rejected by ${invoice.decided_by}, ${time(invoice.decided_at)}. “${invoice.decision_note}”`}
            {STANDS[invoice.status]} {invoice.status === "failed" && invoice.reason}
          </p>
          {invoice.parent && <p className="none">This is {invoice.part} of the file received as <a href={`#/invoice/${invoice.parent.id}`}>{invoice.parent.ref}</a>.</p>}
          {!invoice.parent && invoice.part && <p className="none">This was {invoice.part} of a file that has been deleted.</p>}
        </header>
        {problem && <p className="problem" role="alert">{problem}</p>}
        {failed.length > 0 && (
          <section aria-label="Checks that failed">
            <ul className="faults">{failed.map((check, i) => <Fault key={i} check={check} spots={spots} onChoose={setChosen} />)}</ul>
          </section>
        )}
        {invoice.parts.length > 0 && (
          <ul className="parts">{invoice.parts.map((part) => <li key={part.id}><a href={`#/invoice/${part.id}`}>{part.ref}</a> {part.part}: {part.vendor ?? "not read yet"} {part.number}</li>)}</ul>
        )}
        {extraction && invoice.status !== "split" && (
          <>
            <section>
              <dl className="fields">
                <div className="field">
                  <dt>Read as</dt>
                  <dd>{editable ? (
                    <select className="pick" aria-label="Type of document" value={extraction.doc_type} onChange={(e) => change("doc_type", e.target.value)}>
                      {Object.entries(KINDS).map(([kind, name]) => <option key={kind} value={kind}>{name}</option>)}
                    </select>
                  ) : <span className="cell text">{KINDS[extraction.doc_type] ?? extraction.doc_type}</span>}</dd>
                </div>
                {HEADER.map((name) => {
                  const x = extraction.fields[name];
                  return x && (bookable || x.value !== null) && <Row key={name} path={name} label={invoice.labels[name] ?? name} x={x} chosen={chosen === name} editable={editable} onChoose={setChosen} onChange={change} />;
                })}
              </dl>
            </section>
            {invoice.matching && <Order number={invoice.po_number} rows={invoice.matching} />}
            {bookable && <Lines invoice={invoice} chosen={chosen} editable={editable} onChoose={setChosen} onChange={change} onRows={rows} />}
            {bookable && <Totals invoice={invoice} chosen={chosen} editable={editable} onChoose={setChosen} onChange={change} onRows={rows} />}
          </>
        )}
        {invoice.status === "failed" && me.can.includes("upload") && <p><button className="act" onClick={() => run(send("POST", `/api/invoices/${id}/retry`))}>Try again</button></p>}
        {open && me.can.includes("approve") && invoice.status !== "duplicate" && <Decide key={invoice.version} invoice={invoice} failed={failed} run={run} />}
        {open && !me.can.includes("approve") && <p className="none">A reviewer or manager decides about this invoice.</p>}
        {passed.length > 0 && (
          <details className="passed">
            <summary>{plural(passed.length, "check")} passed</summary>
            <ul>{passed.map((check, i) => <li key={i}>{check.message}{check.equation && <Sum equation={check.equation} />}</li>)}</ul>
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
    </main>
  );
}

function Fault({ check, spots, onChoose }: { check: Check; spots: Spot[]; onChoose: Choose }) {
  const about = ["hidden_text", "text_differs"].includes(check.code) ? [...check.fields, "hidden.0"] : check.fields;
  const target = about.find((path) => spots.some((spot) => spot.path === path)); // a missing value has no place to show
  return (
    <li className={`fault-${check.level}`}>
      <p>{check.message} {target && <button className="plain" onClick={() => onChoose(target)}>Show on the page</button>}</p>
      {check.equation && <Sum equation={check.equation} />}
    </li>
  );
}

interface CellProps { path: string; x: Value; chosen: boolean; editable: boolean; onChoose: Choose; onChange: (path: string, value: string) => void }

/** One value. Selecting it shows its place on the page; a second click opens it for correction. */
function Cell({ path, x, chosen, editable, onChoose, onChange, label }: CellProps & { label: string }) {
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
    <button className={`cell ${x.kind} ${x.status}${chosen ? " chosen" : ""}`} aria-pressed={chosen} title={x.note || (x.raw ? `Printed as “${x.raw}”` : undefined)}
      onClick={() => (chosen && editable ? setText(x.value ?? "") : onChoose(path))}>
      {show(x.kind, x.value) || (needed ? "not found" : "none")}
      {chosen && editable && <span className="hint">click to correct</span>}
    </button>
  );
}

function Row(props: CellProps & { label: string }) {
  return (
    <div className="field">
      <dt>{props.label}</dt>
      <dd><Cell {...props} />{["unconfirmed", "doubtful", "corrected"].includes(props.x.status) && <span className="note">{props.x.note}</span>}</dd>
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
      <thead><tr>{columns.map((c) => <th key={c} className={c === "description" ? undefined : "num"}>{names[c]}</th>)}{editable && <th aria-label="Remove" />}</tr></thead>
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
    return <section className="decide"><button className="act" onClick={() => decide("reject", `Not an invoice: ${(KINDS[kind] ?? kind).toLowerCase()}`)}>Set aside</button></section>;
  }
  const high = failed.some((check) => check.level === "high");
  const asks = invoice.needs_reason;
  return (
    <section className="decide">
      {invoice.obstacle && <p className="obstacle">{invoice.obstacle}</p>}
      <label>{invoice.obstacle ? "Why is this invoice not all right?" : asks ? "Why is this invoice all right, or why not?" : "Note (optional)"}
        <textarea rows={2} value={note} onChange={(e) => setNote(e.target.value)} placeholder={high && !invoice.obstacle ? "For example: called the vendor on the number we have on file, new account confirmed" : ""} />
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
