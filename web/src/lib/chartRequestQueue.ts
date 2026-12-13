/** Shared across grids: at most four chart reads, even during rapid page/range changes. */
let active = 0;
const waiting: (() => void)[] = [];
export async function chartRequest<T>(read: () => Promise<T>): Promise<T> {
  if (active >= 4) await new Promise<void>(resolve => waiting.push(resolve));
  else active++;
  try { return await read(); }
  finally { const next = waiting.shift(); if (next) next(); else active--; }
}
