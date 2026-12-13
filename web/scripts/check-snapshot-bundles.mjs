// Check emitted server traces, so a configuration regression cannot quietly
// copy every chart into page functions or omit data from the read-only API.
import assert from 'node:assert/strict';
import {readFile, readdir, stat} from 'node:fs/promises';
import {dirname, join, relative, resolve} from 'node:path';
import {fileURLToPath} from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const snapshot = join(root, 'snapshot-data');
const app = join(root, '.next/server/app');

async function filesIn(directory) {
  const entries = await readdir(directory, {withFileTypes: true});
  return (await Promise.all(entries.map(entry => {
    const path = join(directory, entry.name);
    return entry.isDirectory() ? filesIn(path) : [path];
  }))).flat();
}

const expected = await filesIn(snapshot);
assert(expected.some(path => path.endsWith('/manifest.json')), 'Missing snapshot manifest');
const summary = [];
for (const route of [
  'page.js.nft.json',
  'runs/[date]/[[...view]]/page.js.nft.json',
  'api/[...path]/route.js.nft.json',
]) {
  const trace = join(app, route);
  const {files} = JSON.parse(await readFile(trace, 'utf8'));
  const traced = new Set(files.map(path => resolve(dirname(trace), path)));
  const bundled = [...traced].filter(path => path.startsWith(snapshot + '/'));
  assert(traced.has(join(snapshot, 'manifest.json')), `${route}: missing run manifest`);
  if (route.startsWith('api/')) {
    for (const file of expected) {
      assert(traced.has(file), `${route}: missing ${relative(snapshot, file)}`);
    }
  } else {
    const unexpected = bundled.filter(path => !['manifest.json', 'manifest.json.gz'].includes(relative(snapshot, path)));
    assert.equal(unexpected.length, 0, `${route}: copied ${unexpected.length} unnecessary snapshot files`);
  }
  const bytes = (await Promise.all(bundled.map(path => stat(path)))).reduce((sum, file) => sum + file.size, 0);
  summary.push({route, snapshotFiles: bundled.length, snapshotBytes: bytes});
}
console.log(JSON.stringify({status: 'PASS', bundles: summary}, null, 2));
