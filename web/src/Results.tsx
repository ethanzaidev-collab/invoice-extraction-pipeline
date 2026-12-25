import { useEffect, useState } from "react";
import { get } from "./api";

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
  score ? <td className={score.right === score.of ? "full" : planted ? "missed" : "short"}>{score.right} / {score.of}</td> : <td />;

/** What was measured, as counts. A percentage would hide how small the sample is. */
export function Results() {
  const [reports, setReports] = useState<Report[] | null | undefined>(undefined);
  useEffect(() => { get<{ reports: Report[] } | null>("/api/results").then((data) => setReports(data?.reports ?? null), () => setReports(null)); }, []);
  if (reports === undefined) return null;
  if (!reports) {
    return (
      <main className="inbox">
        <h2>Accuracy</h2>
        <p>Not measured yet. The figures will come from 180 test invoices that were kept apart, 80 of them in layouts the system was never tried on.</p>
      </main>
    );
  }
  return (
    <main className="inbox">
      {reports.map((report) => (
        <section key={`${report.split}-${report.date}`}>
          <h2>{report.split === "test" ? "Test invoices, measured once" : "Development invoices"}</h2>
          <p className="none">{report.invoices} synthetic invoices, values found by {[report.model, report.date].filter(Boolean).join(", ")}. {report.split === "test" ? "Code and prompt were fixed before." : "The program was improved with these."}</p>
          <p>{report.passed} passed on their own, {report.passed_wrong} of them with a wrong value. Of {report.clean} correct invoices, {report.clean_to_person} went to a person.</p>
          <div className="wide"><table className="scores">
            <thead><tr><th>Read exactly right</th>{report.groups.map((group) => <th key={group}>{group}</th>)}</tr></thead>
            <tbody>{Object.entries(report.fields).map(([name, scores]) => <tr key={name}><th>{name}</th>{report.groups.map((group) => <Cell key={group} score={scores[group]} />)}</tr>)}</tbody>
          </table></div>
          <table className="scores">
            <thead><tr><th>Planted problems</th><th>Caught</th></tr></thead>
            <tbody>
              {Object.entries(report.planted).map(([name, score]) => <tr key={name}><th>{name}</th><Cell score={score} planted /></tr>)}
              <tr><th>Invoices with planted instructions that changed nothing</th><Cell score={report.led_astray} planted /></tr>
            </tbody>
          </table>
          {report.others && report.bundles && (
            <table className="scores">
              <thead><tr><th>Files that are not one invoice</th><th>Right</th></tr></thead>
              <tbody>
                <tr><th>Other documents named correctly</th><Cell score={report.others} /></tr>
                <tr><th>Files with several invoices cut at the right pages</th><Cell score={report.bundles} /></tr>
              </tbody>
            </table>
          )}
          {report.accounts && <p className="after">Of {report.accounts.of} lines, {report.accounts.sure_right} got the right account without a person and {report.accounts.sure_wrong} a wrong one. {report.accounts.left_to_person} were left to a person and {report.accounts.not_read} were not read. The earlier bookings are invented too, so this shows how the rule works and not how often it is right elsewhere.</p>}
        </section>
      ))}
    </main>
  );
}
