/** A message in which numbers such as PO-44723 are not torn apart at the end of a line. */
export const Whole = ({ text }: { text: string }) => <>{text.split(/(\b[A-Z]{1,4}-\d[\w-]*)/).map((part, i) => (i % 2 ? <span key={i} className="nb">{part}</span> : part))}</>;
