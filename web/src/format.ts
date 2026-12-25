/** "-1234567.5" to "-1,234,567.5". Works on the text, so no amount passes through a float. */
export function amount(value: string | null | undefined): string {
  if (!value) return "";
  const match = /^(-?)(\d+)(\.\d+)?$/.exec(value);
  if (!match) return value;
  return `${match[1] ? "\u2212" : ""}${match[2]!.replace(/\B(?=(\d{3})+$)/g, ",")}${match[3] ?? ""}`;
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** Months are written out because 04/11 means two different days. */
export function day(value: string | null | undefined): string {
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(value ?? "");
  return match ? `${Number(match[3])} ${MONTHS[Number(match[2]) - 1]} ${match[1]}` : (value ?? "");
}

export function time(value: string | null | undefined): string {
  if (!value) return "";
  const at = new Date(value);
  return Number.isNaN(at.getTime()) ? value : `${at.getDate()} ${MONTHS[at.getMonth()]}, ${String(at.getHours()).padStart(2, "0")}:${String(at.getMinutes()).padStart(2, "0")}`;
}

export function show(kind: string, value: string | null): string {
  if (value === null) return "";
  if (kind === "money" || kind === "quantity") return amount(value);
  if (kind === "rate") return `${value}%`;
  if (kind === "date") return day(value);
  if (kind === "account") return value.replace(/(.{4})(?=.)/g, "$1 ");
  return value;
}

export const plural = (count: number, one: string, many = `${one}s`): string => `${count} ${count === 1 ? one : many}`;
