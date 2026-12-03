/** Side-by-side layout for overlapping events within a day column (like Google Calendar). */
export type Positioned<T> = { item: T; col: number; cols: number };

export function layoutDay<T>(items: T[], start: (t: T) => number, end: (t: T) => number): Positioned<T>[] {
  const sorted = [...items].sort((a, b) => start(a) - start(b) || end(b) - end(a));
  const out: Positioned<T>[] = [];
  let cluster: Positioned<T>[] = [];
  let clusterEnd = -Infinity;
  let columns: number[] = []; // end time of last event in each column

  const flush = () => {
    const n = columns.length;
    cluster.forEach((p) => (p.cols = n));
    out.push(...cluster);
    cluster = [];
    columns = [];
  };

  for (const it of sorted) {
    const s = start(it);
    const e = end(it);
    if (s >= clusterEnd && cluster.length) flush();
    let col = columns.findIndex((colEnd) => colEnd <= s);
    if (col === -1) {
      col = columns.length;
      columns.push(e);
    } else {
      columns[col] = e;
    }
    cluster.push({ item: it, col, cols: 1 });
    clusterEnd = Math.max(clusterEnd === -Infinity ? e : clusterEnd, e);
  }
  if (cluster.length) flush();
  return out;
}
