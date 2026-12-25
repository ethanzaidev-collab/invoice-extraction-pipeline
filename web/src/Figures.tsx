import { useEffect, useState } from "react";
import { type Figures as Data, get } from "./api";
import { plural, time } from "./format";
import { ring, tick } from "./marks";

const PARTS: { key: "passed" | "approved" | "waiting" | "rejected" | "duplicates" | "failed"; text: string }[] = [
  { key: "passed", text: "passed every check" }, { key: "approved", text: "approved by a person" }, { key: "waiting", text: "waiting for a person" },
  { key: "duplicates", text: "received twice" }, { key: "rejected", text: "rejected" }, { key: "failed", text: "unreadable" },
];

const MOST_PAGES = 40;

/** One document as a small page, marked the way the real one is. */
function Leaf({ seed, kind }: { seed: string; kind: string }) {
  return (
    <svg className="leaf" viewBox="0 0 30 40">
      <path className="paper" d="M1 1H29V39H1Z" /><path className="text" d="M6 8H16M6 17H24M6 22H24M6 27H24" />
      {(kind === "passed" || kind === "approved") && <path className="pencil" d={tick(17.5, 35.5, 1.15)} />}
      {kind === "waiting" && <path className="pencil" d={ring(seed, 13.5, 30.5, 10, 4, 0.62)} />}
    </svg>
  );
}

/** What the system did so far and why invoices stopped. Counts, because a percentage of twelve invoices says little. */
export function Figures() {
  const [data, setData] = useState<Data | null>(null);
  const [problem, setProblem] = useState("");
  useEffect(() => { get<Data>("/api/figures").then(setData, (error: Error) => setProblem(error.message)); }, []);
  if (!data) return problem ? <main className="inbox"><p className="problem" role="alert">{problem}</p></main> : null;
  if (!data.checked) return <main className="inbox"><div className="band"><div><h1>Figures</h1><p>Nothing has been checked yet. Add invoices first.</p></div></div></main>;
  const most = data.reasons[0]?.count ?? 1;
  return (
    <main className="inbox figures">
      <div className="band tall">
        <h1>{data.passed} of {plural(data.checked, "document")} passed without a person</h1>
        <ul className="stacks">{PARTS.map(({ key, text }) => data[key] > 0 && (
          <li key={key} className={key}>
            <p><b>{data[key]}</b> {text}</p>
            <div aria-hidden="true">{Array.from({ length: Math.min(data[key], MOST_PAGES) }, (_, i) => <Leaf key={i} seed={`${key}${i}`} kind={key} />)}{data[key] > MOST_PAGES && <span>and {data[key] - MOST_PAGES} more</span>}</div>
          </li>
        ))}</ul>
      </div>
      <section>
        <h2>Why the others stopped</h2>
        {data.reasons.length === 0 ? <p>None did.</p> : (
          <table className="reasons">
            <tbody>{data.reasons.map((reason) => (
              <tr key={reason.code}><td className="num">{reason.count}</td><th>{reason.text}</th><td className="much"><i style={{ width: `${(100 * reason.count) / most}%` }} /></td></tr>
            ))}</tbody>
          </table>
        )}
        <p className="none">A document can stop for several reasons. What a person corrected later still counts here.</p>
      </section>
      <section>
        <h2>Time and accounts</h2>
        <ul className="plainlist">
          {data.seconds_to_check !== null && <li>Half of the invoices were checked within {plural(Math.max(1, Math.round(data.seconds_to_check)), "second")} of arriving.</li>}
          {data.minutes_to_decide !== null && <li>Half of the decisions by people came within {plural(Math.max(1, Math.round(data.minutes_to_decide)), "minute")}.</li>}
          {data.oldest_waiting && <li>The oldest invoice still waiting arrived {time(data.oldest_waiting)}.</li>}
          {data.lines > 0 && <li>{data.lines_sure} of {plural(data.lines, "line")} got an account from earlier bookings. People chose {data.lines_chosen}.</li>}
        </ul>
      </section>
    </main>
  );
}
