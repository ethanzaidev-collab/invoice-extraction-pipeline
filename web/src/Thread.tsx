import { useEffect, useState } from "react";

/** A line from a value to the place it was read from. Drawn only while both ends can be seen. */
export function Thread({ path, anchor }: { path: string | null; anchor: string | null }) {
  const [line, setLine] = useState<{ x0: number; y0: number; x1: number; y1: number } | null>(null);
  useEffect(() => {
    if (!path || !anchor) return setLine(null);
    let frame = 0;
    const measure = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        const from = document.querySelector(`[data-path="${CSS.escape(path)}"]`), value = document.querySelector(`[data-anchor="${CSS.escape(anchor)}"]`);
        const to = value?.closest("tr") ?? value; // in a table it ends at the row, so it crosses no text
        const [desk, side] = [from?.closest(".pages"), to?.closest(".scroll")];
        if (!from || !to || !desk || !side) return setLine(null);
        const [a, b, c, d] = [from, to, desk, side].map((x) => x.getBoundingClientRect()) as [DOMRect, DOMRect, DOMRect, DOMRect];
        const [ya, yb] = [a.top + a.height / 2, b.top + Math.min(b.height / 2, 22)];
        const seen = c.right <= d.left + 1 && ya > c.top && ya < c.bottom && yb > d.top && yb < d.bottom;
        setLine(seen ? { x0: a.right, y0: ya, x1: b.left - 9, y1: yb } : null);
      });
    };
    measure();
    window.addEventListener("scroll", measure, true);
    window.addEventListener("resize", measure);
    return () => { cancelAnimationFrame(frame); window.removeEventListener("scroll", measure, true); window.removeEventListener("resize", measure); };
  }, [path, anchor]);
  if (!line) return null;
  const { x0, y0, x1, y1 } = line;
  const pull = Math.max(40, (x1 - x0) * 0.45);
  return (
    <svg className="thread" aria-hidden="true">
      <path d={`M${x0} ${y0}C${x0 + pull} ${y0} ${x1 - pull} ${y1} ${x1} ${y1}`} />
      <circle cx={x0} cy={y0} r="3.5" /><circle cx={x1} cy={y1} r="3.5" />
    </svg>
  );
}
