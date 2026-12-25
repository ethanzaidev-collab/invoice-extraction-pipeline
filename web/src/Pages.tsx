import { useEffect, useRef } from "react";
import type { Detail, Place } from "./api";
import { ring, tick } from "./marks";

export interface Spot { path: string; label: string; place: Place; mark: "none" | "tick" | "review" | "high"; last: boolean; clear?: number }

/** The original with its marks. The browser shows pictures made by the server and never opens the uploaded file. */
export function Pages({ invoice, spots, chosen, lit, onChoose, onHover }: { invoice: Detail; spots: Spot[]; chosen: string | null; lit: string | null; onChoose: (path: string) => void; onHover: (path: string | null) => void }) {
  const holder = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (chosen) holder.current?.querySelector(`[data-path="${CSS.escape(chosen)}"]`)?.scrollIntoView({ block: "center", behavior: "smooth" });
  }, [chosen]);
  return (
    <div className="pages" ref={holder}>
      {invoice.pages.map((page) => {
        const { width: W, height: H } = page;
        return (
          <figure key={page.number}>
            <div className="sheet" style={{ aspectRatio: `${W} / ${H}` }}>
              <img src={`/api/invoices/${invoice.id}/pages/${page.number + 1}`} alt={`Page ${page.number + 1} of ${invoice.filename}`} />
              <svg viewBox={`0 0 ${W} ${H}`}>
                {spots.filter((spot) => spot.place.page === page.number).map((spot, i) => {
                  const { path, place, mark } = spot;
                  const [x, y, w, h] = [place.x0 * W, place.y0 * H, (place.x1 - place.x0) * W, (place.y1 - place.y0) * H];
                  const state = path === chosen ? " chosen" : path === lit ? " lit" : "";
                  return (
                    <g key={`${path}-${i}`} className={`mark-${mark}`}>
                      {(mark === "review" || mark === "high") && <path className="pencil" d={ring(path, x, y, w, h)} />}
                      {mark === "tick" && spot.last && <path className="pencil" d={tick(x + w + 5.5 + (spot.clear ?? 0) * h, y + h * 0.82, 0.78)} />}
                      <rect data-path={path} className={`hit${state}`} x={x - 2.5} y={y - 1.5} width={w + 5} height={h + 3} rx="1"
                        onClick={() => onChoose(path)} onMouseEnter={() => onHover(path)} onMouseLeave={() => onHover(null)}><title>{spot.label}</title></rect>
                    </g>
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
        );
      })}
    </div>
  );
}
