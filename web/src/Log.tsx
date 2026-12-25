import { useEffect, useState } from "react";
import { type LogEntry, get } from "./api";
import { time } from "./format";

const describe = (detail: Record<string, unknown>): string =>
  Object.entries(detail)
    .filter(([, value]) => value !== null && value !== "" && !(Array.isArray(value) && value.length === 0))
    .map(([key, value]) => `${key}: ${Array.isArray(value) ? value.join(", ") : String(value)}`)
    .join("; ");

export function Log() {
  const [log, setLog] = useState<{ problem: string | null; entries: LogEntry[] } | null>(null);
  useEffect(() => { get<{ problem: string | null; entries: LogEntry[] }>("/api/audit").then(setLog, () => setLog({ problem: "The log could not be read.", entries: [] })); }, []);
  if (!log) return null;
  return (
    <main className="inbox">
      <h2>Activity log</h2>
      <p className={log.problem ? "problem" : "none"}>{log.problem ?? "The log is whole: no entry was changed or removed."}</p>
      <table className="list log">
        <thead><tr><th>When</th><th>Who</th><th>What</th><th>Invoice</th><th>Details</th></tr></thead>
        <tbody>
          {log.entries.map((entry) => (
            <tr key={entry.id}><td className="date">{time(entry.at)}</td><td>{entry.user}</td><td>{entry.action}</td><td className="ref">{entry.invoice}</td><td className="why">{describe(entry.detail)}</td></tr>
          ))}
        </tbody>
      </table>
    </main>
  );
}
