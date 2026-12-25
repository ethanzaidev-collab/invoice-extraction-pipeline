import type { Equation } from "./api";
import { amount } from "./format";

const LONGEST = 9;

/** A check written out the way it would be done on paper. */
export function Sum({ equation }: { equation: Equation }) {
  const { parts, result, printed, difference } = equation;
  const right = Number(difference) === 0;
  if (parts.some(([sign]) => sign === "×")) {
    return (
      <p className="product">
        {parts.map(([sign, value], i) => <span key={i}>{sign && <i>{sign}</i>}{amount(value)}</span>)}<i>=</i><span>{amount(result)}</span>
        {!right && <span className="off">but {amount(printed)} is printed</span>}
      </p>
    );
  }
  const shown = parts.length > LONGEST ? [...parts.slice(0, 4), null, ...parts.slice(-3)] : parts;
  return (
    <table className="sum">
      <tbody>
        {shown.map((part, i) =>
          part ? <tr key={i}><td>{part[0]}</td><td>{amount(part[1])}</td><td /></tr> : <tr key={i}><td /><td className="more">{parts.length - 7} more</td><td /></tr>,
        )}
        <tr className="line"><td /><td>{amount(result)}</td><td>is what it adds up to</td></tr>
        {!right && <tr className="off"><td /><td>{amount(printed)}</td><td>is printed, {amount(difference.replace("-", ""))} {difference.startsWith("-") ? "less" : "more"}</td></tr>}
      </tbody>
    </table>
  );
}
