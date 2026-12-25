/** An auditor's pencil: a tick beside a figure that was proven, a ring around one that was not. */

/** Small steady irregularities. The same value is always marked the same way. */
function hand(seed: string): () => number {
  let h = 2166136261;
  for (const c of seed) h = Math.imul(h ^ c.charCodeAt(0), 16777619);
  return () => {
    h = Math.imul(h ^ (h >>> 15), 2246822507);
    h = Math.imul(h ^ (h >>> 13), 3266489909);
    return ((h ^= h >>> 16) >>> 0) / 4294967296;
  };
}

/** A ring drawn by hand around a box: not quite closed, the end passing outside the start. */
export function ring(seed: string, x: number, y: number, w: number, h: number, loose = 1): string {
  const r = hand(seed);
  const [start, phase, lean] = [-2.4 + r() * 0.6, r() * 6, (r() - 0.5) * 1.6];
  const squareness = w / h > 5 ? 0.62 : 0.86;
  const bend = (v: number) => Math.sign(v) * Math.abs(v) ** squareness;
  const points = Array.from({ length: 37 }, (_, i) => {
    const along = i / 36;
    const a = start + along * (2 * Math.PI + 0.5);
    const out = (3.2 + along * 2.4 + 0.7 * Math.sin(2 * a + phase)) * loose;
    return [x + w / 2 + bend(Math.cos(a)) * (w / 2 + out + 1.5), y + h / 2 + bend(Math.sin(a)) * (h / 2 + out - 0.6) + lean * Math.cos(a)] as const;
  });
  const at = (p: readonly [number, number]) => `${p[0].toFixed(1)} ${p[1].toFixed(1)}`;
  let path = `M${at(points[0]!)}`;
  for (let i = 1; i < points.length - 1; i++) {
    const [p, q] = [points[i]!, points[i + 1]!];
    path += `Q${at(p)} ${((p[0] + q[0]) / 2).toFixed(1)} ${((p[1] + q[1]) / 2).toFixed(1)}`;
  }
  return path;
}

/** A tick whose corner stands at x, y. */
export const tick = (x: number, y: number, size = 1): string => {
  const at = (dx: number, dy: number) => `${(x + dx * size).toFixed(1)} ${(y + dy * size).toFixed(1)}`;
  return `M${at(-3, -3.2)}C${at(-2, -2.4)} ${at(-0.8, -1.2)} ${at(0, 0)}C${at(1.2, -3.6)} ${at(3.4, -7.4)} ${at(6.6, -10)}`;
};

export function Tick({ why }: { why?: string }) {
  return (
    <svg className="tick" viewBox="0 0 12 13" aria-hidden="true">{why && <title>{why}</title>}<path d={tick(4.2, 11.4)} /></svg>
  );
}

/** Words with a ring around them. */
export function Ringed({ children }: { children: string }) {
  const width = children.length * 7.4 + 6;
  return (
    <span className="ringed">
      {children}
      <svg viewBox={`-10 -9 ${width + 20} 38`} preserveAspectRatio="none" aria-hidden="true"><path d={ring(children, 0, 0, width, 20)} /></svg>
    </span>
  );
}
