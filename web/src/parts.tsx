import { type LucideIcon, ArchiveX, BadgePercent, Calculator, CalendarX, CircleCheck, CircleHelp, Copy, EyeOff, FileCode, FileQuestion, Files, Hash, Landmark, Package, ScanText, SearchX, Store, Tag, TrendingUp, UserCheck } from "lucide-react";
import type { ReactNode } from "react";
import type { Status, Summary } from "./api";
import { amount } from "./format";

const ICONS: Record<string, LucideIcon> = {
  bank_account: Landmark, other_account: Landmark, hidden_text: EyeOff, text_differs: ScanText, einvoice: FileCode, einvoice_differs: FileCode,
  total: Calculator, lines_sum: Calculator, line_math: Calculator, sign: Calculator, tax_math: BadgePercent, tax_bases: BadgePercent, tax_sum: BadgePercent, line_rates: BadgePercent, tax_id: Hash,
  dates: CalendarX, terms: CalendarX, vendor: Store, duplicate: Copy, possible_duplicate: Copy, two_numbers: Hash, number_format: Hash,
  purchase_order: Package, order_items: Package, order_price: Package, order_quantity: Package, order_total: Package, goods_received: Package,
  large_amount: TrendingUp, unusual_amount: TrendingUp, account_missing: Tag, account_unsure: Tag, document_type: FileQuestion, several_documents: Files, overlooked: SearchX, evidence: SearchX, required: SearchX,
  needs_review: UserCheck,
};

/** The kind of problem as a small sign. Its colour says how serious it is. */
export function Sign({ code, tone }: { code: string; tone: "red" | "amber" | "green" | "plain" }) {
  const Icon = tone === "green" ? CircleCheck : (ICONS[code] ?? (tone === "plain" ? ArchiveX : CircleHelp));
  return <span className={`sign ${tone}`}><Icon size={17} strokeWidth={1.9} aria-hidden="true" /></span>;
}

export const NAMES: Record<Status, string> = {
  received: "Waiting", reading: "Being read", ready: "Passed", needs_review: "Review", high_risk: "High risk",
  duplicate: "Duplicate", failed: "Unreadable", approved: "Approved", rejected: "Rejected", split: "Taken apart",
};
export const TONES: Record<Status, "red" | "amber" | "green" | "plain"> = {
  received: "plain", reading: "plain", ready: "green", approved: "green", needs_review: "amber", failed: "amber", high_risk: "red", duplicate: "plain", rejected: "plain", split: "plain",
};
export const Pill = ({ status }: { status: Status }) => <span className={`pill ${TONES[status]}`}>{NAMES[status]}</span>;

export const OPEN: Status[] = ["high_risk", "needs_review", "failed"];
export const PASSED: Status[] = ["ready", "approved"];
export const ASIDE: Status[] = ["duplicate", "rejected", "split"];
const are = (rows: Summary[], kinds: Status[]) => rows.filter((row) => kinds.includes(row.status));
/** The dangerous ones first, then the newest. The list and the arrows on an invoice go through them in the same order. */
export const waiting = (rows: Summary[]) => are(rows, OPEN).sort((a, b) => OPEN.indexOf(a.status) - OPEN.indexOf(b.status) || b.id - a.id);
export const passed = (rows: Summary[]) => are(rows, PASSED);
export const aside = (rows: Summary[]) => are(rows, ASIDE);
export const working = (rows: Summary[]) => are(rows, ["received", "reading"]);

/** 2142 reads as 2,142. */
export const count = (value: ReactNode) => (typeof value === "number" ? amount(String(value)) : value);

/** A few counts side by side. */
export function Stats({ items }: { items: { name: string; value: ReactNode; of?: ReactNode; tone?: string }[] }) {
  return <dl className="stats">{items.map((item) => <div key={item.name}><dt>{item.name}</dt><dd className={item.tone}>{count(item.value)}{item.of !== undefined && <i> of {count(item.of)}</i>}</dd></div>)}</dl>;
}

export const Money = ({ value, currency }: { value: string | null; currency: string | null | undefined }) => (value ? <>{amount(value)} <small>{currency}</small></> : null);

const SMALL = new Set(["co", "inc", "ltd", "llc", "gmbh", "pte"]);
export const initials = (name: string) => name.split(/[\s.,]+/).filter((word) => word && !SMALL.has(word.toLowerCase())).slice(0, 2).map((word) => word[0]!.toUpperCase()).join("");
