import { performance } from 'node:perf_hooks';
import { columnLabel } from '../src/utils/format';
import { insertCol, insertRow, resolveLayout, validateLayout } from '../src/utils/tableOps';
import type { TableLayout } from '../src/types/api';

function measure(label: string, fn: () => void, rounds = 5) {
  fn();
  const times: number[] = [];
  for (let i = 0; i < rounds; i += 1) {
    const start = performance.now();
    fn();
    times.push(performance.now() - start);
  }
  times.sort((a, b) => a - b);
  console.log(`${label}: median ${times[Math.floor(times.length / 2)].toFixed(2)} ms, max ${times.at(-1)!.toFixed(2)} ms`);
}

const cells: Record<string, string> = {};
for (let r = 0; r < 499; r += 1) {
  for (let c = 0; c < 99; c += 1) {
    cells[`${columnLabel(c)}${r + 1}`] = `${r}-${c}`;
  }
}
const base: TableLayout = {
  rows: 499,
  cols: 99,
  headerRows: 2,
  rowHeights: Array(499).fill(10),
  colWidths: Array(99).fill(60),
  merges: [{ r1: 0, c1: 0, r2: 1, c2: 1 }],
  cellTypes: { A3: { type: 'number' } },
};

measure('resolveLayout 500x100', () => {
  const layout = resolveLayout(base, {});
  validateLayout(layout);
}, 20);
measure('insertRow 500x100 cells sync', () => {
  insertRow(base, 249, cells, {}, {});
}, 10);
measure('insertCol 100 cols cells sync', () => {
  insertCol(base, 98, cells, {}, {});
}, 10);
