"use client";

import { useState } from "react";
import { PERSONAL_HY_SOURCE, parsePersonalHyCsv, validHyReading, usePersonalHy, type PersonalHyReading } from "@/lib/personalHy";

export function PersonalHyEditor({ asOf }: { asOf: string }) {
  const { reading, readings, save, clear } = usePersonalHy(asOf);
  const [date, setDate] = useState(asOf);
  const [value, setValue] = useState("");
  const [imported, setImported] = useState<PersonalHyReading[] | null>(null);
  const [message, setMessage] = useState("");
  const csvStart = new Date(`${asOf}T00:00:00Z`);
  csvStart.setUTCDate(csvStart.getUTCDate() - 90);
  const downloadUrl = `https://fred.stlouisfed.org/graph/fredgraph.csv?id=BAMLH0A0HYM2&cosd=${csvStart.toISOString().slice(0, 10)}&coed=${asOf}`;
  const saveValue = () => {
    const reading = { date, value: value.trim() === "" ? NaN : Number(value.replace(",", ".")), source: "manual" as const };
    if (!validHyReading(reading)) { setMessage("Enter a valid observation date and spread from 0 to 100 percent (for example 3.25, not 325 bps)."); return; }
    try { save([reading]); setMessage(date > asOf ? "Saved privately. This later observation is not used for the selected snapshot." : "HY reading saved privately in this browser."); }
    catch { setMessage("Could not save. Browser storage is unavailable or full."); }
  };
  return (
    <details className="mt-3 rounded border border-[var(--border)] p-3 text-xs">
      <summary className="min-h-8 cursor-pointer font-medium text-[var(--fg)]">Personal HY reading · this browser</summary>
      <div className="mt-2 space-y-3">
        <p className="leading-relaxed text-[var(--fg-muted)]">Add the ICE BofA US High Yield spread from <a href={PERSONAL_HY_SOURCE} target="_blank" rel="noopener noreferrer" className="underline">FRED</a> for your personal view. Stored on this device; no server upload or automatic download.</p>
        {reading ? <p>Eligible observation: <strong>{reading.value.toFixed(2)}%</strong> · {reading.date} · {reading.source === "fred_csv" ? "FRED CSV import" : "manual entry"}</p> : <p className="text-[var(--fg-faint)]">No personal observation dated on or before {asOf}.</p>}
        {reading ? <p className="text-[var(--fg-faint)]">Personal overlay{reading.savedAt ? ` saved ${new Date(reading.savedAt).toLocaleDateString()}` : ""}. This does not rewrite the original scan or prove the observation was available when that scan ran.</p> : null}
        <div className="flex flex-wrap gap-2">
          <label className="flex min-w-0 flex-1 flex-col gap-1">Spread (%)<input type="text" inputMode="decimal" value={value} onChange={(e) => setValue(e.target.value)} placeholder="3.25" className="min-h-10 w-full rounded border border-[var(--border)] bg-[var(--surface-2)] px-2" /></label>
          <label className="flex min-w-0 flex-1 flex-col gap-1">Observation date<input type="date" value={date} onChange={(e) => setDate(e.target.value)} className="min-h-10 w-full rounded border border-[var(--border)] bg-[var(--surface-2)] px-2" /></label>
        </div>
        <button type="button" onClick={saveValue} className="min-h-10 rounded bg-[var(--accent)] px-3 text-[var(--accent-fg,#fff)]">Save personal reading</button>
        <label className="block rounded border border-[var(--border)] p-2">Or import a FRED CSV<input type="file" accept=".csv,text/csv" className="mt-2 block w-full min-w-0" onChange={async (e) => {
          const file = e.target.files?.[0]; e.target.value = ""; if (!file) return;
          try { if (file.size > 5000000) throw new Error("CSV is too large (maximum 5 MB)."); setImported(parsePersonalHyCsv(await file.text())); setMessage(""); }
          catch (err) { setImported(null); setMessage(err instanceof Error ? err.message : "Could not read CSV."); }
        }} /></label>
        <a href={downloadUrl} target="_blank" rel="noopener noreferrer" className="inline-flex min-h-10 items-center underline">Download the last 90 days from FRED, then import here</a>
        {imported ? <div className="space-y-2 rounded bg-[var(--surface-2)] p-2"><p>Preview: {imported.length} observations · {imported[0].date} to {imported.at(-1)?.date}. Matching dates will be replaced; other readings stay.</p><button type="button" className="min-h-10 rounded border border-[var(--border)] px-3" onClick={() => { try { save(imported); setImported(null); setMessage("CSV observations saved privately."); } catch { setMessage("Could not save. Browser storage is unavailable or full."); } }}>Confirm CSV import</button><button type="button" className="min-h-10 px-3" onClick={() => setImported(null)}>Cancel</button></div> : null}
        {readings.length ? <button type="button" className="min-h-10 text-[var(--fg-faint)] underline" onClick={() => { if (window.confirm("Remove all personal HY readings from this browser?")) { try { clear(); setMessage("Personal HY readings removed."); } catch { setMessage("Could not remove readings."); } } }}>Remove personal HY readings</button> : null}
        <p role="status" className="text-[var(--fg-muted)]">{message}</p>
      </div>
    </details>
  );
}
