import { useEffect, useRef } from "react";
import type { Detail, Place } from "./api";

export interface Spot { path: string; label: string; place: Place; tone: "read" | "amber" | "red"; flag?: string; margin?: number; twice?: boolean }

const share = (value: number) => `${(value * 100).toFixed(3)}%`;

/** The original with every value's place marked. The browser shows pictures made by the server and never opens the uploaded file. */
export function Pages({ invoice, spots, chosen, lit, onChoose, onHover }: { invoice: Detail; spots: Spot[]; chosen: string | null; lit: string | null; onChoose: (path: string) => void; onHover: (path: string | null) => void }) {
  const holder = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (chosen) holder.current?.querySelector(`[data-path="${CSS.escape(chosen)}"]`)?.scrollIntoView({ block: "center", behavior: "smooth" });
  }, [chosen]);
  return (
    <div className="canvas" ref={holder}>
      {invoice.pages.map((page) => (
        <figure key={page.number}>
          <div className="sheet" style={{ aspectRatio: `${page.width} / ${page.height}` }}>
            <img src={`/api/invoices/${invoice.id}/pages/${page.number + 1}`} alt={`Page ${page.number + 1} of ${invoice.filename}`} />
            {spots.filter((spot) => spot.place.page === page.number).map((spot, i) => {
              const { x0, y0, x1, y1 } = spot.place;
              return (
                <button key={`${spot.path}-${i}`} data-path={spot.path} className={`box ${spot.tone}${spot.twice ? " twice" : ""}${spot.path === chosen ? " chosen" : spot.path === lit ? " lit" : ""}`} tabIndex={-1} title={spot.label}
                  style={{ left: `calc(${share(x0)} - 4px)`, top: `calc(${share(y0)} - 2px)`, width: `calc(${share(x1 - x0)} + 8px)`, height: `calc(${share(y1 - y0)} + 4px)` }}
                  onClick={() => onChoose(spot.path)} onMouseEnter={() => onHover(spot.path)} onMouseLeave={() => onHover(null)} />
              );
            })}
            {spots.filter((spot) => spot.flag && spot.place.page === page.number).map((spot) => (
              <span key={spot.path} className={`flag ${spot.tone}${spot.margin === undefined ? "" : " margin"}`}
                style={spot.margin === undefined ? { left: `calc(${share(spot.place.x1)} + 12px)`, top: share((spot.place.y0 + spot.place.y1) / 2) } : { top: share(spot.margin) }}>{spot.flag}</span>
            ))}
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
