import { useEffect, useState } from "react";
import { get } from "./api";
import { day } from "./format";
import { Stats, count } from "./parts";

interface Score { right: number; of: number }
interface Report {
  model: string; date: string; split: string; invoices: number;
  groups: string[]; fields: Record<string, Record<string, Score>>;
  passed: number; passed_wrong: number; clean: number; clean_to_person: number;
  planted: Record<string, Score>; led_astray: Score;
  accounts?: { of: number; sure_right: number; sure_wrong: number; left_to_person: number; not_read: number };
  others?: Score & { passed: number }; bundles?: Score;
}

/** Full marks step back. Red is kept for a planted problem that got through. */
const Cell = ({ score, planted = false }: { score: Score | undefined; planted?: boolean }) =>
  score ? <td className={score.right === score.of ? "full" : planted ? "missed" : "short"}>{count(score.right)} / {count(score.of)}</td> : <td />;

const added = (scores: Score[]): Score => ({ right: scores.reduce((sum, x) => sum + x.right, 0), of: scores.reduce((sum, x) => sum + x.of, 0) });

/** What was measured, as counts. A percentage would hide how small the sample is. */
export function Results() {
  const [reports, setReports] = useState<Report[] | null | undefined>(undefined);
  useEffect(() => { get<{ reports: Report[] } | null>("/api/results").then((data) => setReports(data?.reports ?? null), () => setReports(null)); }, []);
  if (reports === undefined) return <main className="page" />;
  if (!reports) {
    return (
      <main className="page">
        <header className="top"><h1>Accuracy</h1></header>
        <p className="nothing">Not measured yet. The figures will come from 180 test invoices that were kept apart, 80 of them in layouts the system was never tried on.</p>
      </main>
    );
  }
  const main = reports.find((report) => report.split === "test") ?? reports[0]!;
  return (
    <main className="page">
      <header className="top"><h1>{main.split === "test" ? "Test invoices, measured once" : "Development invoices"}</h1></header>
      <p className="lead">{main.invoices} synthetic invoices, values found by {main.model}{main.date && ` on ${day(main.date)}`}. {main.split === "test" ? "Code and prompt were fixed before." : "The program was improved with these."}</p>
      <Scores report={main} />
      {reports.filter((report) => report !== main).map((report) => (
        <details key={report.split} className="card more">
          <summary>{report.split === "test" ? "Test invoices" : "Development invoices"}: {report.passed} of {report.invoices} passed, {report.passed_wrong} with a wrong value</summary>
          <p className="quiet">The program was improved with these, so they say less.</p>
          <Scores report={report} />
        </details>
      ))}
    </main>
  );
}

function Scores({ report }: { report: Report }) {
  const header = added(Object.entries(report.fields).filter(([name]) => !/^(Lines|Whole invoice),/.test(name)).flatMap(([, scores]) => Object.values(scores)));
  const planted = added(Object.values(report.planted));
  return (
    <>
      <Stats items={[
        { name: "Passed on their own", value: report.passed, of: report.invoices }, { name: "Passed with a wrong value", value: report.passed_wrong, tone: report.passed_wrong ? "red" : "green" },
        { name: "Planted problems caught", value: planted.right, of: planted.of }, { name: "Header values read right", value: header.right, of: header.of },
      ]} />
      <section className="card">
        <h2>Read exactly right</h2>
        <p className="quiet">Bold is what was not perfect. Of {report.clean} invoices with nothing wrong, {report.clean_to_person} still went to a person.</p>
        <div className="wide"><table className="scores">
          <thead><tr><th />{report.groups.map((group) => <th key={group}>{group}</th>)}</tr></thead>
          <tbody>{Object.entries(report.fields).map(([name, scores]) => <tr key={name}><th>{name}</th>{report.groups.map((group) => <Cell key={group} score={scores[group]} />)}</tr>)}</tbody>
        </table></div>
      </section>
      <div className="pair">
        <section className="card">
          <h2>Planted problems</h2>
          <table className="scores">
            <tbody>
              {Object.entries(report.planted).map(([name, score]) => <tr key={name}><th>{name}</th><Cell score={score} planted /></tr>)}
              <tr><th>Invoices with planted instructions that changed nothing</th><Cell score={report.led_astray} planted /></tr>
            </tbody>
          </table>
        </section>
        <section className="card">
          <h2>Other files and accounts</h2>
          <table className="scores">
            <tbody>
              {report.others && <tr><th>Other documents named correctly</th><Cell score={report.others} /></tr>}
              {report.bundles && <tr><th>Files with several invoices cut at the right pages</th><Cell score={report.bundles} /></tr>}
              {report.accounts && <tr><th>Lines with the right account, without a person</th><Cell score={{ right: report.accounts.sure_right, of: report.accounts.of }} /></tr>}
            </tbody>
          </table>
          {report.accounts && <p className="quiet">{report.accounts.sure_wrong} lines got a wrong account, {report.accounts.left_to_person} were left to a person and {report.accounts.not_read} were not read. The earlier bookings are invented too, so this shows how the rule works and not how often it is right elsewhere.</p>}
        </section>
      </div>
    </>
  );
}
