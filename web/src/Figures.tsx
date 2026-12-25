import { useEffect, useState } from "react";
import { type Figures as Data, type Summary, get } from "./api";
import { plural, time } from "./format";
import { NAMES, Stats, TONES } from "./parts";

const MOST = 60;
const ORDER = ["ready", "approved", "high_risk", "needs_review", "failed", "duplicate", "rejected"];

/** What the system did so far and why invoices stopped. Counts, because a percentage of twelve invoices says little. */
export function Figures({ rows = [] }: { rows?: Summary[] }) {
  const [data, setData] = useState<Data | null>(null);
  const [problem, setProblem] = useState("");
  useEffect(() => { get<Data>("/api/figures").then(setData, (error: Error) => setProblem(error.message)); }, [rows]);
  if (!data) return <main className="page">{problem && <p className="problem" role="alert">{problem}</p>}</main>;
  if (!data.checked) return <main className="page"><header className="top"><h1>Figures</h1></header><p className="nothing">Nothing has been checked yet. Add invoices first.</p></main>;
  const most = data.reasons[0]?.count ?? 1;
  const files = rows.filter((row) => ORDER.includes(row.status)).sort((a, b) => ORDER.indexOf(a.status) - ORDER.indexOf(b.status) || b.id - a.id);
  const facts = [
    data.seconds_to_check !== null && ["Checked within", plural(Math.max(1, Math.round(data.seconds_to_check)), "second"), "for half of the invoices, counted from their arrival"],
    data.minutes_to_decide !== null && ["Decided within", plural(Math.max(1, Math.round(data.minutes_to_decide)), "minute"), "for half of those that went to a person"],
    data.oldest_waiting && ["Waiting longest", time(data.oldest_waiting), "is when the oldest open invoice arrived"],
  ].filter(Boolean) as [string, string, string][];
  return (
    <main className="page figures">
      <header className="top"><h1>{data.passed} of {plural(data.checked, "document")} passed without a person</h1></header>
      <Stats items={[
        { name: "Waiting for a person", value: data.waiting }, { name: "Approved by a person", value: data.approved },
        { name: "Received twice", value: data.duplicates }, { name: "Lines with a known account", value: data.lines_sure, of: data.lines },
      ]} />
      {files.length > 0 && (
        <section className="card">
          <h2>Every document so far</h2>
          <ul className="legend"><li className="green">passed or approved</li><li className="red">high risk</li><li className="amber">review</li><li className="plain">set aside</li></ul>
          <ul className="wall">{files.slice(0, MOST).map((row) => <li key={row.id}><a className={TONES[row.status]} href={`#/invoice/${row.id}`} title={`${row.vendor ?? row.filename}: ${NAMES[row.status]}`}><img src={`/api/invoices/${row.id}/pages/1`} alt={`${row.vendor ?? row.filename}, ${NAMES[row.status]}`} loading="lazy" /></a></li>)}</ul>
          {files.length > MOST && <p className="quiet">and {files.length - MOST} more</p>}
        </section>
      )}
      <div className="pair">
        <section className="card">
          <h2>Why the others stopped</h2>
          {data.reasons.length === 0 ? <p>None did.</p> : <ul className="reasons">{data.reasons.map((reason) => <li key={reason.code}><span>{reason.text}</span><i aria-hidden="true"><i style={{ width: `${(100 * reason.count) / most}%` }} /></i><b>{reason.count}</b></li>)}</ul>}
          <p className="quiet">A document can stop for several reasons. What a person corrected later still counts here.</p>
        </section>
        <section className="card">
          <h2>Time and accounts</h2>
          <dl className="told">
            {facts.map(([name, value, rest]) => <div key={name}><dt>{name}</dt><dd>{value}<small>{rest}</small></dd></div>)}
            {data.lines > 0 && <div><dt>Accounts</dt><dd>{data.lines_sure} of {plural(data.lines, "line")}<small>got one from earlier bookings, and people chose {data.lines_chosen}</small></dd></div>}
          </dl>
        </section>
      </div>
    </main>
  );
}
