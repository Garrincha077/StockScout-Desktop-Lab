"use client";

import Link from "next/link";
import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { Check, Download, Smartphone } from "lucide-react";

type InstallEvent = Event & {
  prompt: () => Promise<void>;
  userChoice: Promise<{ outcome: "accepted" | "dismissed" }>;
};
type InstallState = {
  available: boolean;
  standalone: boolean;
  installed: boolean;
  busy: boolean;
  message: string;
  install: () => Promise<void>;
};
const InstallContext = createContext<InstallState | null>(null);

/** Capture the one-use browser event even when the install page isn't open yet. */
export function PwaInstallProvider({ children }: { children: React.ReactNode }) {
  const pending = useRef<InstallEvent | null>(null);
  const prompting = useRef(false);
  const completed = useRef(false);
  const [available, setAvailable] = useState(false);
  const [standalone, setStandalone] = useState(false);
  const [installed, setInstalled] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");

  useEffect(() => {
    const mode = window.matchMedia("(display-mode: standalone)");
    const updateMode = () => setStandalone(mode.matches);
    const beforeInstall = (event: Event) => {
      event.preventDefault();
      pending.current = event as InstallEvent;
      setAvailable(true);
      setMessage("");
    };
    const appInstalled = () => {
      completed.current = true;
      pending.current = null;
      setAvailable(false);
      setInstalled(true);
      setMessage("StockScout je instaliran. Ikonu pronađi na početnom zaslonu ili među aplikacijama.");
    };
    updateMode();
    mode.addEventListener("change", updateMode);
    window.addEventListener("beforeinstallprompt", beforeInstall);
    window.addEventListener("appinstalled", appInstalled);
    return () => {
      mode.removeEventListener("change", updateMode);
      window.removeEventListener("beforeinstallprompt", beforeInstall);
      window.removeEventListener("appinstalled", appInstalled);
    };
  }, []);

  const install = useCallback(async () => {
    const event = pending.current;
    if (!event || prompting.current) return;
    prompting.current = true;
    pending.current = null;
    setAvailable(false);
    setBusy(true);
    try {
      await event.prompt();
      const choice = await event.userChoice;
      // Acceptance alone is not proof that Android finished installation.
      if (!completed.current) setMessage(choice.outcome === "accepted"
        ? "Zahtjev je prihvaćen. Chrome dovršava instalaciju."
        : "Instalacija je otkazana. Možeš pokušati ponovno kroz Chromeov izbornik ⋮.");
    } catch {
      if (!completed.current) setMessage("Chrome nije otvorio instalaciju. Koristi izbornik ⋮ i korake ispod.");
    } finally {
      prompting.current = false;
      setBusy(false);
    }
  }, []);

  return <InstallContext.Provider value={{ available, standalone, installed, busy, message, install }}>{children}</InstallContext.Provider>;
}

export function PwaInstallCard() {
  const state = useContext(InstallContext);
  if (!state) throw new Error("PwaInstallCard requires PwaInstallProvider");
  const { available, standalone, installed, busy, message, install } = state;
  return (
    <section aria-labelledby="install-title" className="overflow-hidden rounded-3xl border border-[var(--border)] bg-[var(--surface-1)]">
      <div className="flex items-center gap-4 p-5 sm:p-6">
        {/* A fixed local icon needs neither an image proxy nor a network dependency. */}
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src="/icons/stockscout-v2-192.png" width={80} height={80} alt="" className="h-20 w-20 shrink-0 rounded-[18px]" />
        <div><p className="mb-1 text-xs font-medium tracking-widest text-emerald-300">TVOJ TRŽIŠNI RADAR</p><h1 id="install-title" className="text-2xl font-semibold tracking-tight">StockScout</h1><p className="mt-1 text-sm text-[var(--fg-muted)]">Na tvojem početnom zaslonu.</p></div>
      </div>
      <div className="space-y-5 border-t border-[var(--border)] p-5 sm:p-6">
        <p className="text-sm leading-relaxed text-[var(--fg-muted)]">Isti grafovi, screenovi i watchliste u zasebnom prozoru, s više prostora na mobitelu. Ikona otvara najnoviji spremljeni pregled.</p>
        {standalone || installed ? (
          <p className="flex items-start gap-2 text-sm text-emerald-300"><Check className="h-5 w-5 shrink-0" />{standalone ? "StockScout je otvoren kao aplikacija." : "Instalacija je dovršena."}</p>
        ) : (
          <div className="space-y-2">
            {available || busy ? <button type="button" onClick={install} disabled={busy} className="flex min-h-12 w-full items-center justify-center gap-2 rounded-xl bg-emerald-300 px-4 font-semibold text-slate-950 transition-colors hover:bg-emerald-200 disabled:bg-[var(--surface-3)] disabled:text-[var(--fg-muted)]">
              <Download className="h-5 w-5" />{busy ? "Chrome otvara instalaciju…" : "Instaliraj StockScout"}
            </button> : <a href="#android-install-steps" className="flex min-h-12 w-full items-center justify-center gap-2 rounded-xl bg-emerald-300 px-4 text-sm font-semibold text-slate-950 hover:bg-emerald-200"><Smartphone className="h-5 w-5" />Kako instalirati na Android</a>}
            {!available && !busy && <p className="text-xs leading-relaxed text-[var(--fg-muted)]">Koristi Chromeov izbornik ⋮ prema koracima ispod. Ako Chrome ponudi izravnu instalaciju, pojavit će se gumb „Instaliraj StockScout”.</p>}
          </div>
        )}
        <p role="status" aria-live="polite" className={message ? "text-sm leading-relaxed text-[var(--accent-strong)]" : "sr-only"}>{message}</p>
        {!standalone && !installed && <div id="android-install-steps" className="scroll-mt-4 rounded-2xl bg-[var(--surface-0)] p-4">
          <h2 className="flex items-center gap-2 text-sm font-semibold"><Smartphone className="h-4 w-4" />Na Androidu</h2>
          <ol className="mt-3 list-decimal space-y-3 pl-5 text-sm leading-relaxed text-[var(--fg-muted)]">
            <li>Otvori ovu stranicu u <strong className="text-[var(--fg)]">Chromeu na mobitelu</strong>.</li>
            <li>Dodirni <strong className="text-[var(--fg)]">⋮ → Instaliraj i izradi prečac → Instaliraj</strong>. U nekim verzijama piše „Instaliraj aplikaciju”.</li>
            <li>Potvrdi instalaciju, pa otvori novu StockScout ikonu.</li>
          </ol>
          <a className="mt-3 inline-flex min-h-11 items-center text-sm text-[var(--accent-strong)] underline" href="https://support.google.com/chrome/answer/9658361?co=GENIE.Platform%3DAndroid&hl=en" target="_blank" rel="noreferrer">Googleove upute za instalaciju</a>
        </div>}
        <div className="space-y-2 text-xs leading-relaxed text-[var(--fg-muted)]">
          <p>Za podatke je potrebna internetska veza. Cijene su iz završenih tržišnih sesija; datum ostaje vidljiv u aplikaciji.</p>
          <p>Watchliste, crteži i bilješke ostaju u ovom pregledniku. Alerti se provjeravaju dok je aplikacija otvorena. Instalacija ne uključuje pozadinske push obavijesti.</p>
        </div>
        <Link href="/" prefetch={false} className="flex min-h-12 items-center justify-center rounded-xl border border-[var(--border)] px-4 text-sm font-medium hover:bg-[var(--surface-2)]">Otvori najnoviji pregled</Link>
      </div>
    </section>
  );
}
