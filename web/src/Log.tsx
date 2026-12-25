import { ShieldAlert, ShieldCheck } from "lucide-react";
import { useEffect, useState } from "react";
import { type LogEntry, get } from "./api";
import { time } from "./format";
import { Pill } from "./parts";
import { Whole } from "./Whole";

export function Log() {
  const [log, setLog] = useState<{ problem: string | null; entries: LogEntry[] } | null>(null);
  useEffect(() => { get<{ problem: string | null; entries: LogEntry[] }>("/api/audit").then(setLog, () => setLog({ problem: "The log could not be read.", entries: [] })); }, []);
  if (!log) return <main className="page" />;
  const Shield = log.problem ? ShieldAlert : ShieldCheck;
  return (
    <main className="page">
      <header className="top"><h1>Activity log</h1></header>
      <p className={log.problem ? "chain red" : "chain green"} role={log.problem ? "alert" : undefined}><Shield size={18} strokeWidth={1.9} aria-hidden="true" />{log.problem ?? "The chain is whole: no entry was changed or taken out of it."}</p>
      <div className="wide">
        <table className="log">
          <thead><tr><th>When</th><th>Who</th><th>What</th><th>Invoice</th><th>Details</th></tr></thead>
          <tbody>
            {log.entries.map((entry) => (
              <tr key={entry.id}><td>{time(entry.at)}</td><td>{entry.user}</td><td><b>{entry.action[0]!.toUpperCase() + entry.action.slice(1)}</b></td><td>{entry.invoice}</td><td>{entry.result && <Pill status={entry.result} />}<Whole text={entry.says} /></td></tr>
            ))}
          </tbody>
        </table>
      </div>
    </main>
  );
}
