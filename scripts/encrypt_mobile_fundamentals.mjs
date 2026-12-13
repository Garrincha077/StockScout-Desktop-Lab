import { readFile, writeFile, mkdir } from 'node:fs/promises';
import path from 'node:path';
import { encryptFundamentals } from '../web/src/lib/privateFundamentalEnvelope.ts';

const [input, root] = process.argv.slice(2);
if (!input || !root) throw new Error('Usage: encrypt_mobile_fundamentals.mjs INPUT SNAPSHOT_ROOT');
const secret = process.env.FUNDAMENTALS_DATA_KEY;
if (!secret) throw new Error('FUNDAMENTALS_DATA_KEY missing');
const data = JSON.parse(await readFile(input, 'utf8'));
const manifest = JSON.parse(await readFile(path.join(root, 'manifest.json'), 'utf8'));
if (data.schemaVersion !== 'stockscout-fundamentals/v2' || data.sessionDate !== manifest.marketDataDate) throw new Error('Private/public session mismatch');
// Authenticated metadata binds observations to the market session. Recovery may mint a new snapshot ID.
const envelope = encryptFundamentals(data, secret);
await mkdir(path.join(root, 'private'), { recursive: true });
await writeFile(path.join(root, 'private', 'fundamentals.enc.json'), JSON.stringify(envelope));
manifest.fundamentals = { available: true, generatedAt: data.generatedAt, sessionDate: data.sessionDate, dataVersion: data.dataVersion, coverage: data.coverage, stopReason: data.stopReason };
await writeFile(path.join(root, 'manifest.json'), JSON.stringify(manifest));
console.log(JSON.stringify({ encrypted: true, session: data.sessionDate, coverage: data.coverage }));
