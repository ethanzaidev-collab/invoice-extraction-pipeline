import { type DragEvent, useCallback, useEffect, useRef, useState } from "react";
import { type Me, type Status, type Summary, download, get, send, upload } from "./api";
import { amount, day, plural } from "./format";

const GROUPS: { title: string; empty: string; status: Status[] }[] = [
  { title: "Needs a person", empty: "Nothing is waiting for a decision.", status: ["high_risk", "needs_review", "failed"] },
  { title: "Passed every check", empty: "No invoice has passed on its own yet.", status: ["ready", "approved"] },
  { title: "Set aside", empty: "", status: ["duplicate", "rejected", "split"] },
];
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
  const working = rows.filter((row) => row.status === "received" || row.status === "reading");
  const unsent = rows.filter((row) => ["ready", "approved"].includes(row.status) && !row.exported.includes("ledger")).length;
  return (
    <main className="inbox">
      {can("upload") && (
        <section className={over ? "drop over" : "drop"} onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)} onDrop={drop} aria-label="Add invoices">
          <p>{rows.length ? "Drop more invoices here" : "Drop invoices here to start. PDF, JPG, PNG and e-invoice XML, scanned or not."}</p>
          <button className="act" onClick={() => picker.current?.click()}>Choose files</button>
          <input ref={picker} type="file" multiple hidden accept=".pdf,.jpg,.jpeg,.png,.xml" onChange={(e) => { void add(e.target.files); e.target.value = ""; }} />
        </section>
      )}
      <p className="message" role="status">{message}</p>
      {working.length > 0 && (
        <section>
          <h2>Being read</h2>
          <table className="list"><tbody>
            {working.map((row) => <tr key={row.id}><td className="ref">{row.ref}</td><td>{row.filename}</td><td className="why">{NAMES[row.status]}</td></tr>)}
          </tbody></table>
        </section>
      )}
      {rows.length > 0 && GROUPS.map((group) => {
        const mine = rows.filter((row) => group.status.includes(row.status));
        if (!mine.length && !group.empty) return null;
        return (
          <section key={group.title}>
            <div className="head">
              <h2>{group.title} <span className="count">{mine.length}</span></h2>
              {group.title === "Passed every check" && can("export") && mine.length > 0 && (
                <div className="actions">
                  <button onClick={toCsv}>Save as CSV</button>
                  <button className="act" onClick={toLedger}>Send {unsent || ""} to the ledger</button>
                </div>
              )}
            </div>
            {mine.length ? <List rows={mine} /> : <p className="none">{group.empty}</p>}
          </section>
        );
      })}
    </main>
  );
}

function List({ rows }: { rows: Summary[] }) {
  return (
    <table className="list invoices">
      <thead><tr><th>Received</th><th>Vendor</th><th>Number</th><th>Dated</th><th className="num">Total</th><th>Where it stands</th></tr></thead>
      <tbody>
        {rows.map((row) => (
          <tr key={row.id} className={row.status} onClick={() => { window.location.hash = `#/invoice/${row.id}`; }}>
            <td className="ref"><a href={`#/invoice/${row.id}`} onClick={(e) => e.stopPropagation()}>{row.ref}</a></td>
            <td><strong>{row.vendor ?? row.filename}</strong>{row.scanned && <span className="aside"> scan</span>}{row.part && <span className="aside"> {row.part}</span>}</td>
            <td className="code">{row.number}</td>
            <td className="date">{day(row.issue_date)}</td>
            <td className="num">{row.total && <>{amount(row.total)} <span className="cur">{row.currency}</span></>}</td>
            <td className="why">
              <span className={`tag ${row.status}`}>{NAMES[row.status]}</span>
              {row.status === "split" ? "It held several invoices. Each is listed on its own." : row.reason}{row.open_checks > 1 && ` And ${row.open_checks - 1} more.`}
              {row.exported.includes("ledger") && "In the ledger."}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
