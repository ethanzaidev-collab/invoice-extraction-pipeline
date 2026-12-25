import { ChevronRight, CircleCheck, Download, LoaderCircle, Search, SendHorizontal, Upload } from "lucide-react";
import { type DragEvent, useCallback, useEffect, useRef, useState } from "react";
import { type EarlierFile, type Me, type Summary, download, get, send, upload } from "./api";
import { amount, day, plural, time } from "./format";
import { ASIDE, Money, Pill, Sign, Stats, TONES, aside, passed, waiting, working } from "./parts";
import { Whole } from "./Whole";

export type View = "open" | "passed" | "aside";
const TITLES: Record<View, string> = { open: "Needs you", passed: "Passed", aside: "Set aside" };
const EMPTY: Record<View, [string, string]> = {
  open: ["Nothing waits for you", "Invoices that fail a check show up here."],
  passed: ["Nothing has passed yet", "Invoices that pass every check, or that a person approves, are kept here until they go to the ledger."],
  aside: ["Nothing was set aside", "Second copies, rejected invoices and files with several invoices end up here."],
};

const matches = (row: Summary, words: string) => {
  const text = [row.vendor, row.number, row.filename, row.ref, row.total, amount(row.total), row.issue?.title].join(" ").toLowerCase();
  return words.toLowerCase().split(/\s+/).every((word) => text.includes(word));
};

export function Inbox({ me, rows, view, reload, reader = "" }: { me: Me; rows: Summary[] | null; view: View; reload: () => Promise<void>; reader?: string }) {
  const [message, setMessage] = useState("");
  const [over, setOver] = useState(false);
  const [words, setWords] = useState("");
  const [only, setOnly] = useState<"all" | "high_risk" | "other">("all");
  const [earlier, setEarlier] = useState<EarlierFile[]>([]);
  const picker = useRef<HTMLInputElement>(null);
  const can = (what: string) => me.can.includes(what);
  const exports = view === "passed" && me.can.includes("export");
  const list = useCallback(() => (exports ? get<EarlierFile[]>("/api/exports/files").then(setEarlier, () => undefined) : Promise.resolve()), [exports]);
  useEffect(() => { void list(); }, [list]);

  const add = async (files: FileList | null) => {
    if (!files?.length) return;
    const problems: string[] = [];
    for (const file of Array.from(files)) {
      await upload(file).catch((error: Error) => problems.push(`${file.name}: ${error.message}`));
      void reload();
    }
    setMessage(problems.join(" "));
  };
  const drop = (event: DragEvent) => { event.preventDefault(); setOver(false); void add(event.dataTransfer.files); };

  const toLedger = () =>
    send<{ sent: string[]; waiting: number; problem: string | null }>("POST", "/api/exports/ledger").then((result) => {
      const sent = result.sent.length ? `${plural(result.sent.length, "invoice")} sent to the ledger.` : "Nothing new to send: the ledger already has every accepted invoice.";
      const done = result.sent.length ? `${plural(result.sent.length, "invoice")} sent to the ledger. ` : "";
      setMessage(result.problem ? `${done}${result.problem} ${plural(result.waiting, "invoice")} not sent. The next export tries again.` : sent);
      return reload();
    }, (error: Error) => setMessage(error.message));
  const toCsv = () =>
    download("csv").then((count) => {
      setMessage(count ? `${plural(count, "invoice")} saved as invoices.csv.` : "Nothing new to save: every accepted invoice is in an earlier CSV file.");
      return Promise.all([reload(), list()]);
    }, (error: Error) => setMessage(error.message));
  const again = (file: EarlierFile) =>
    download(file.target, file.id).then((count) => setMessage(`The file of ${time(file.at)} saved once more, with ${plural(count, "invoice")}.`), (error: Error) => setMessage(error.message));

  if (!rows) return <main className="page" />;
  const all = { open: waiting, passed, aside }[view](rows);
  const high = all.filter((row) => row.status === "high_risk").length;
  const shown = all.filter((row) => (view !== "open" || only === "all" || (row.status === "high_risk") === (only === "high_risk")) && matches(row, words));
  const reading = working(rows);
  const checked = rows.filter((row) => row.status !== "split").length - reading.length;
  const alone = rows.filter((row) => row.status === "ready").length;
  const unsent = view === "passed" ? all.filter((row) => !row.exported.includes("ledger")).length : 0;
  const files = <><button className="main" onClick={() => picker.current?.click()}><Upload size={16} strokeWidth={2} aria-hidden="true" />Add invoices</button>
    <input ref={picker} type="file" multiple hidden accept=".pdf,.jpg,.jpeg,.png,.xml" onChange={(e) => { void add(e.target.files); e.target.value = ""; }} /></>;
  return (
    <main className="page" onDragOver={(e) => { if (can("upload")) { e.preventDefault(); setOver(true); } }} onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node)) setOver(false); }} onDrop={can("upload") ? drop : undefined}>
      <header className="top">
        <h1>{TITLES[view]}</h1>
        {all.length > 0 && <label className="search"><Search size={16} strokeWidth={1.9} aria-hidden="true" /><input type="search" aria-label="Search" placeholder="Vendor, number, amount" value={words} onChange={(e) => setWords(e.target.value)} /></label>}
        {view === "passed" && can("export") && all.length > 0 && <>
          <button onClick={toCsv}><Download size={16} strokeWidth={1.9} aria-hidden="true" />Save as CSV</button>
          <button className="main" onClick={toLedger}><SendHorizontal size={16} strokeWidth={2} aria-hidden="true" />{unsent ? `Send ${unsent} to the ledger` : "Send to the ledger"}</button>
        </>}
        {view !== "passed" && can("upload") && files}
      </header>
      <p className="message" role="status">{message}</p>
      {exports && earlier.length > 0 && (
        <details className="more earlier">
          <summary>Earlier files</summary>
          <ul>{earlier.map((file) => (
            <li key={file.id}><span>{file.target.toUpperCase()} with {plural(file.invoices, "invoice")}</span><small>{file.by}, {time(file.at)}</small>
              <button className="link" onClick={() => void again(file)}>Save it again</button></li>
          ))}</ul>
        </details>
      )}
      {view === "open" && checked > 0 && (
        <Stats items={[
          { name: "Waiting for a person", value: all.length }, { name: "High risk", value: high, tone: high ? "red" : undefined },
          { name: "Passed on their own", value: alone, of: checked }, { name: "In the ledger", value: rows.filter((row) => row.exported.includes("ledger")).length },
        ]} />
      )}
      {reading.length > 0 && (
        <section className="reading" aria-label="Being read">
          <h2>{plural(reading.length, "file")} being read</h2>
          <ul>{reading.map((row) => <li key={row.id} className={row.status}><LoaderCircle size={15} strokeWidth={2.2} aria-hidden="true" />{row.filename}</li>)}</ul>
        </section>
      )}
      {view === "open" && all.length > 0 && (
        <div className="tabs" role="group" aria-label="Show">
          {([["all", "All", all.length], ["high_risk", "High risk", high], ["other", "Review", all.length - high]] as const).map(([key, name, count]) => (
            <button key={key} aria-pressed={only === key} onClick={() => setOnly(key)}>{name}<i>{count}</i></button>
          ))}
        </div>
      )}
      {shown.length > 0 ? <ul className={`rows ${view}`}>{shown.map((row) => <Row key={row.id} row={row} view={view} />)}</ul>
        : all.length > 0 ? <p className="nothing">Nothing here matches {words ? `“${words}”` : "this choice"}.</p>
        : (reading.length === 0 || view !== "open") && (
          <div className="empty">
            <CircleCheck size={34} strokeWidth={1.4} aria-hidden="true" />
            <h2>{rows.length || view !== "open" ? EMPTY[view][0] : "No invoices yet"}</h2>
            <p>{rows.length || view !== "open" ? EMPTY[view][1] : "Drop files anywhere on this page. PDF, JPG, PNG and e-invoice XML, scanned or not."}</p>
          </div>
        )}
      <p className="foot">{reader}</p>
      {over && <div className="dropping"><div><Upload size={30} strokeWidth={1.6} aria-hidden="true" /><b>Let go to add them</b></div></div>}
    </main>
  );
}

function Row({ row, view }: { row: Summary; view: View }) {
  const [blank, setBlank] = useState(false);
  const sent = row.exported.includes("ledger");
  // Nothing is wrong with it any more, and it still waits: somebody corrected it, and correcting never approves.
  const corrected = row.status === "needs_review" && !row.issue;
  const title = corrected ? "Corrected, waits for approval" : view === "passed" ? (sent ? "In the ledger" : row.refused ? "Not taken by the ledger" : "Ready for the ledger") : row.status === "split" ? "Held several invoices" : row.status === "failed" ? "Could not be read" : (row.issue?.title ?? "Rejected");
  const detail = corrected ? "Every check passes now" : view === "passed" ? (row.refused && !sent ? "Open it to see why" : row.doc_type === "credit_note" ? "Credit note" : row.due_date && `Due ${day(row.due_date)}`) : row.status === "split" ? "Each is listed on its own" : (row.issue?.detail ?? row.reason);
  return (
    <li>
      <a className={`row ${row.status}`} href={`#/invoice/${row.id}`}>
        <span className="thumb">{!blank && <img src={`/api/invoices/${row.id}/pages/1`} alt="" loading="lazy" onError={() => setBlank(true)} />}</span>
        <span className="who"><b>{row.vendor ?? row.filename}</b><small>{[row.number ?? row.ref, day(row.issue_date), row.part, row.scanned && "scan"].filter(Boolean).join(", ")}</small></span>
        <span className="issue"><Sign code={row.issue?.code ?? row.status} tone={TONES[row.status]} /><span><b>{title}{row.open_checks > 1 && !ASIDE.includes(row.status) && <em>+{row.open_checks - 1}</em>}</b><small title={detail ?? undefined}>{detail && <Whole text={detail} />}</small></span></span>
        <Pill status={row.status} />
        <span className="sum-of"><Money value={row.total} currency={row.currency} /></span>
        <ChevronRight className="go" size={18} strokeWidth={1.75} aria-hidden="true" />
      </a>
    </li>
  );
}
