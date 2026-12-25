import { useEffect, useRef } from "react";
import type { Detail, Place } from "./api";

export interface Spot { path: string; label: string; place: Place; tone: string }

/** The original with every value's place marked. The browser shows pictures made by the server and never opens the uploaded file. */
export function Pages({ invoice, spots, chosen, onChoose }: { invoice: Detail; spots: Spot[]; chosen: string | null; onChoose: (path: string) => void }) {
  const holder = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (chosen) holder.current?.querySelector(`[data-path="${CSS.escape(chosen)}"]`)?.scrollIntoView({ block: "center", behavior: "smooth" });
  }, [chosen]);
  return (
    <div className="pages" ref={holder}>
      {invoice.pages.map((page) => (
        <figure key={page.number}>
          <div className="sheet" style={{ aspectRatio: `${page.width} / ${page.height}` }}>
            <img src={`/api/invoices/${invoice.id}/pages/${page.number + 1}`} alt={`Page ${page.number + 1} of ${invoice.filename}`} />
            <svg viewBox="0 0 1000 1000" preserveAspectRatio="none">
              {spots.filter((spot) => spot.place.page === page.number).map((spot, i) => {
                const { x0, y0, x1, y1 } = spot.place;
                return (
                  <rect key={`${spot.path}-${i}`} data-path={spot.path} className={`${spot.tone}${spot.path === chosen ? " chosen" : ""}`} onClick={() => onChoose(spot.path)}
                    x={x0 * 1000 - 3} y={y0 * 1000 - 1.5} width={(x1 - x0) * 1000 + 6} height={(y1 - y0) * 1000 + 3}><title>{spot.label}</title></rect>
                );
              })}
            </svg>
          </div>
          <figcaption>
            Page {page.number + 1} of {invoice.pages.length}
            {page.source === "data" && ", drawn from the e-invoice data"}
            {page.source === "ocr" && `, read from a scan${page.rotation || page.skew ? " that was turned straight first" : ""}`}
          </figcaption>
        </figure>
      ))}
    </div>
  );
}
