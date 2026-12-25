import { type DragEvent, useCallback, useEffect, useRef, useState } from "react";
import { type Me, type Status, type Summary, download, get, send, upload } from "./api";
import { amount, day, plural } from "./format";
import { Ringed, Tick } from "./marks";
import { Whole } from "./Whole";

const OPEN: Status[] = ["high_risk", "needs_review", "failed"];
const PASSED: Status[] = ["ready", "approved"];
const ASIDE: Status[] = ["duplicate", "rejected", "split"];
const NAMES: Record<Status, string> = {
  received: "Waiting", reading: "Being read", ready: "Passed", needs_review: "Review", high_risk: "High risk",
  duplicate: "Duplicate", failed: "Unreadable", approved: "Approved", rejected: "Rejected", split: "Taken apart",
};

export function Inbox({ me }: { me: Me }) {
  const [rows, setRows] = useState<Summary[] | null>(null);
  const [message, setMessage] = useState("");
  const [over, setOver] = useState(false);
  const picker = useRef<HTMLInputElement>(null);
  const can = (what: string) => me.can.includes(what);

  const load = useCallback(() => get<Summary[]>("/api/invoices").then(setRows, (error: Error) => setMessage(error.message)), []);
  const busy = rows?.some((row) => row.status === "received" || row.status === "reading") ?? false;
  useEffect(() => { void load(); }, [load]);
  useEffect(() => {
    if (!busy) return;
    const timer = setInterval(load, 900);
    return () => clearInterval(timer);
  }, [busy, load]);

  const add = async (files: FileList | null) => {
    if (!files?.length) return;
    const problems: string[] = [];
    for (const file of Array.from(files)) {
      await upload(file).catch((error: Error) => problems.push(`${file.name}: ${error.message}`));
      void load();
    }
    setMessage(problems.join(" "));
  };
  const drop = (event: DragEvent) => { event.preventDefault(); setOver(false); void add(event.dataTransfer.files); };

  const toLedger = () =>
    send<{ sent: string[]; waiting: number; problem: string | null }>("POST", "/api/exports/ledger").then((result) => {
      const sent = result.sent.length ? `${plural(result.sent.length, "invoice")} sent to the ledger.` : "Nothing new to send: the ledger already has every accepted invoice.";
      setMessage(result.problem ? `${result.problem} ${plural(result.waiting, "invoice")} will be sent next time.` : sent);
      return load();
    }, (error: Error) => setMessage(error.message));
  const toCsv = () =>
    download("csv").then((count) => {
      setMessage(count ? `${plural(count, "invoice")} saved as invoices.csv.` : "Nothing new to save: every accepted invoice is in an earlier CSV file.");
      return load();
    }, (error: Error) => setMessage(error.message));

  if (!rows) return null;
  const are = (kinds: Status[]) => rows.filter((row) => kinds.includes(row.status));
  const working = are(["received", "reading"]);
  const waiting = are(OPEN).sort((a, b) => OPEN.indexOf(a.status) - OPEN.indexOf(b.status) || b.id - a.id);
  const [passed, aside] = [are(PASSED), are(ASIDE)];
  const unsent = passed.filter((row) => !row.exported.includes("ledger")).length;
  const rest = [passed.length && `${passed.length} passed every check`, aside.length && `${aside.length} ${aside.length === 1 ? "was" : "were"} set aside`].filter(Boolean).join(", ");
  return (
    <main className="inbox">
      <div className={over ? "band over" : "band"} onDragOver={(e) => { if (can("upload")) { e.preventDefault(); setOver(true); } }} onDragLeave={() => setOver(false)} onDrop={can("upload") ? drop : undefined}>
        <div>
          <h1>{!rows.length ? "Nothing on the desk yet" : waiting.length ? `${waiting.length === 1 ? "1 needs" : `${waiting.length} need`} a person` : "Nothing waits for a person"}</h1>
          <p>{!rows.length ? "Drop invoices here to start. PDF, JPG, PNG and e-invoice XML, scanned or not." : working.length ? `${plural(working.length, "file")} being read. ${rest && `${rest}.`}` : `${rest || "No invoice has passed on its own yet"}.`}</p>
        </div>
        {can("upload") && (
          <div className="drop">
            <p>{over ? "Let go to add them" : "Drop files anywhere here, or"}</p>
            <button onClick={() => picker.current?.click()}>Choose files</button>
            <input ref={picker} type="file" multiple hidden accept=".pdf,.jpg,.jpeg,.png,.xml" onChange={(e) => { void add(e.target.files); e.target.value = ""; }} />
          </div>
        )}
      </div>
      <p className="message" role="status">{message}</p>
      {working.length > 0 && (
        <section>
          <h2>Being read</h2>
          <ul className="working">{working.map((row) => <li key={row.id} className={row.status}>{row.filename}</li>)}</ul>
        </section>
      )}
      {waiting.length > 0 && <ul className="queue" aria-label="Needs a person">{waiting.map((row) => <Slip key={row.id} row={row} />)}</ul>}
      {passed.length > 0 && (
        <section>
          <div className="head">
            <h2>Passed every check</h2>
            {can("export") && (
              <div className="actions">
                <button onClick={toCsv}>Save as CSV</button>
                <button className="act" onClick={toLedger}>{unsent ? `Send ${unsent} to the ledger` : "Send to the ledger"}</button>
              </div>
            )}
          </div>
          <Book rows={passed} />
        </section>
      )}
      {aside.length > 0 && <section><div className="head"><h2>Set aside</h2></div><Book rows={aside} /></section>}
    </main>
  );
}

const open = (row: Summary) => { window.location.hash = `#/invoice/${row.id}`; };
const Origin = ({ row }: { row: Summary }) => <>{row.scanned && <span className="aside"> scan</span>}{row.part && <span className="aside"> {row.part}</span>}</>;

/** One that waits: the top of its first page, whom it is from, what is wrong, how much. */
function Slip({ row }: { row: Summary }) {
  const [blank, setBlank] = useState(false);
  return (
    <li className={`slip ${row.status}`} onClick={() => open(row)}>
      <div className="peek">{!blank && <img src={`/api/invoices/${row.id}/pages/1`} alt="" loading="lazy" onError={() => setBlank(true)} />}</div>
      <div className="from">
        <a href={`#/invoice/${row.id}`} onClick={(e) => e.stopPropagation()}>{row.vendor ?? row.filename}</a><Origin row={row} />
        <p>{[row.number, day(row.issue_date)].filter(Boolean).join(", ") || row.ref}</p>
      </div>
      <p className="why">{row.status === "high_risk" ? <Ringed>High risk</Ringed> : <b className={row.status}>{NAMES[row.status]}</b>}<span>{row.reason && <Whole text={row.reason} />}{row.open_checks > 1 && <span className="aside"> And {row.open_checks - 1} more.</span>}</span></p>
      <p className="money">{row.total && <>{amount(row.total)} <span>{row.currency}</span></>}</p>
    </li>
  );
}

/** What needs nobody, kept like a ledger: one line each. */
function Book({ rows }: { rows: Summary[] }) {
  return (
    <table className="book">
      <thead><tr><th aria-label="Checked" /><th>Vendor</th><th>Number</th><th>Dated</th><th className="num">Total</th><th>{PASSED.includes(rows[0]!.status) ? "Ledger" : "Why"}</th></tr></thead>
      <tbody>
        {rows.map((row) => (
          <tr key={row.id} className={row.status} onClick={() => open(row)}>
            <td className="mark">{PASSED.includes(row.status) && <Tick />}</td>
            <td><a href={`#/invoice/${row.id}`} onClick={(e) => e.stopPropagation()}>{row.vendor ?? row.filename}</a><Origin row={row} /></td>
            <td className="code">{row.number}</td>
            <td className="date">{day(row.issue_date)}</td>
            <td className="num">{row.total && <>{amount(row.total)} <span className="aside">{row.currency}</span></>}</td>
            <td className="where">
              {row.status === "split" ? "Held several invoices. Each is listed on its own." : PASSED.includes(row.status) ? `${row.exported.includes("ledger") ? "Sent" : "Not sent"}${row.status === "approved" ? ", approved by a person" : ""}` : row.reason ?? NAMES[row.status]}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
