"use client";

import { Bell, BookOpen, Database, Gauge, Grid3x3, Layers, LayoutDashboard, LineChart, Radar, Rocket, Star, TrendingUp, Zap, type LucideIcon } from "lucide-react";
import { Card, CardHeader } from "./ui/Card";
import { Badge } from "./Badge";
import { ACTIONABILITY_HELP, NAV_HELP, SCORE_COMPONENTS, SETUP_HELP } from "@/lib/helpText";
import { displayRunLabel } from "@/lib/runs";
import { defaultSwingRules, SWING_PRESETS, SWING_SOURCES, type SwingPresetId } from "@/lib/swing";

function swingRuleDescription(id: SwingPresetId) {
  const rule = defaultSwingRules(id);
  switch (id) {
    case "bull_snorts": return `Daily promjena > ${rule.minDayGainPct}% i RVOL ≥ ${rule.minRvol20}×. Strong Move varijanta prema Deepvueu.`;
    case "rvol3_up": case "rvol2_up": return `Daily promjena > ${rule.minDayGainPct}% i RVOL ≥ ${rule.minRvol20}×. Up Day varijanta iz Kellovih slajdova.`;
    case "doublers_ytd": return `YTD prinos > ${rule.minYtdReturnPct}%; samo obične dionice.`;
    case "highs52": return `Današnji high > svi highovi prethodne 252 NYSE sesije, uz beta > ${rule.minBeta}.`;
    case "gappers": return `Današnji open > prethodni close za više od ${rule.minGapPct}%.`;
    case "strength_down": return `Dionica > ${rule.minDayGainPct}% dok je ${rule.benchmark} ≤ ${rule.maxMarketReturnPct}%, uz beta > ${rule.minBeta}.`;
  }
}

const phaseRows = [
  ["watch / coil / squeeze", "Priprema. Zgusnute EMA grupe, dry-up ili baza postoje, ali jos nema pravog volume thrusta."],
  ["drying_up / compression", "Supply se povlaci. Trazi se mirniji volumen blizu pivota ili support zone."],
  ["thrusting / stack_thrust / launching", "Trigger. Cijena probija EMA band, pivot ili bazu uz relativno jak volumen."],
  ["trendline_breakout / confirmed", "Jaca potvrda. Thrust plus proboj linije otpora, follow-through ili RS/price confirmation."],
  ["extended / too late", "Setup postoji, ali cijena je vec pobjegla predaleko od bandova, pivota ili 30W SMA."],
];

const ICON_BY_NAV_KEY: Record<string, LucideIcon> = {
  dashboard: LayoutDashboard,
  screener: LineChart,
  "swing-trade": TrendingUp,
  accumulation: Radar,
  launch: Zap,
  stages: Layers,
  watchlist: Star,
  "crash-bases": Radar,
  groups: Grid3x3,
  ipos: Rocket,
  etfs: Layers,
  macro: TrendingUp,
  alerts: Bell,
  settings: Database,
};

const tabRows: Array<{ icon: LucideIcon; title: string; text: string }> = NAV_HELP
  .filter((item) => item.key in ICON_BY_NAV_KEY)
  .map((item) => ({ icon: ICON_BY_NAV_KEY[item.key], title: item.label, text: item.text }));

export function HelpView({ date }: { date: string }) {
  return (
    <div className="h-[calc(var(--scout-viewport-h)-var(--topbar-h)-var(--preview-banner-h))] overflow-auto px-4 py-4 sm:px-6">
      <div className="mx-auto flex max-w-6xl flex-col gap-4">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <div className="mb-1 inline-flex items-center gap-2 text-[11px] font-semibold uppercase tracking-wider text-[var(--fg-faint)]">
              <BookOpen className="h-3.5 w-3.5" />
              Scout guide
            </div>
            <h1 className="text-xl font-semibold tracking-tight">Kako koristiti screener</h1>
          </div>
          <span className="font-mono text-xs text-[var(--fg-faint)]">{displayRunLabel(date)}</span>
        </div>

        <section className="grid gap-4 lg:grid-cols-[1.2fr_0.8fr]">
          <Card>
            <CardHeader title="Dnevni workflow" />
            <div className="space-y-3 px-4 py-4 text-sm text-[var(--fg-muted)]">
              <p>
                Prvo otvori Dashboard i provjeri datum izvještaja i Market Stress izvore. Weekly Base Review daje početni
                pregled dugih baza s ravnom/rastućom 30W i poboljšanjem RS-a. Na weekly grafu provjeri starije otpore,
                zatim na daily grafu trigger i invalidaciju. Momentum i postojeći leaderi imaju zaseban pregled.
              </p>
              <div className="grid gap-2 sm:grid-cols-6">
                {["Market context", "Weekly base", "Overhead", "Daily timing", "Review note", "Watchlist"].map((step, idx) => (
                  <div key={step} className="rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--surface-2)] px-3 py-2">
                    <div className="text-[10px] font-semibold uppercase tracking-wider text-[var(--fg-faint)]">Step {idx + 1}</div>
                    <div className="text-xs font-semibold text-[var(--fg)]">{step}</div>
                  </div>
                ))}
              </div>
              <p>
                Ako je trziste slabo, Watch i Focus su vazniji od Actionable. Ako je trziste potvrdeno,
                Launch/Triggered i najbolji Focus kandidati dobivaju prioritet.
              </p>
              <p>Weekly Base Review je prilagodljiv filter postojećih podataka, bez promjene scanner scorea. Duljina detektirane baze nije starost cijelog trenda; količinu overhead otpora još treba pregledati na grafu.</p>
            </div>
          </Card>

          <Card>
            <CardHeader title="Sortiranje i povratak" />
            <div className="space-y-3 px-4 py-4 text-sm text-[var(--fg-muted)]">
              <p>
                Klik na novi stupac dodaje kriterij istom multisortu koji koristi Controls, redom odabira, do tri stupca.
                Klik na već sortirani stupac mijenja smjer na njegovom mjestu; × uklanja taj kriterij.
                Brojevi 1, 2 i 3 pokazuju redoslijed odabira. U Grid prikazu kriteriji su dostupni iznad kartica.
                Swing Trade koristi jedan kriterij prema metrici odabranog screena.
              </p>
              <p>
                <span className="font-semibold text-[var(--fg)]">Exact</span> sortira strogo po vrijednosti.
                <span className="font-semibold text-[var(--fg)]"> Smart</span> grupira slične vrijednosti kada je aktivan jedan kriterij.
                Dva ili tri kriterija koriste Composite prosjek percentile rankova svih odabranih stupaca.
              </p>
              <p>
                Tab pamti filtere, sort mode, sort kriterije i poziciju u tablici. Kada otvoris ticker i vratis se,
                trebao bi ostati u istom radnom kontekstu.
              </p>
              <p>Spremljeni screen čuva bucket, readiness, setup, risk način i napredne uvjete. Clear filters vraća puni pregled; CSV izvozi trenutni filtrirani skup.</p>
              <p>Na mobitelu Controls otvara kontekst, filtere i puni redoslijed sortiranja. Dodaj stupac, odaberi smjer strelicom ili ukloni kriterij; dva ili tri kriterija koriste Composite prosjek percentile rankova. Exact i Smart primjenjuju se samo na jedan kriterij.</p>
            </div>
          </Card>
        </section>

        <Card>
          <CardHeader title="Graf na mobitelu" />
          <div className="space-y-2 px-4 py-4 text-sm text-[var(--fg-muted)]">
            <p>Detalj tickera ima jedan zajednički skrol: graf je prvi, a trade plan, fundamentali i bilješke dostupni su u sekcijama ispod. Gore/dolje skrola stranicu, lijevo/desno pomiče graf, a dva prsta zumiraju.</p>
            <p>W i D biraju weekly strukturu ili daily timing. Opcije sadrže RS, LOG, razine i alate. Za promjenu crteža uključi uređivanje; Završi uređivanje vraća običan pregled.</p>
            <p>Gumb za puni ekran povećava isti graf. Izlazak čuva zoom, raspon i crteže te vraća položaj stranice. Na punom ekranu oba smjera povlačenja pomiču graf.</p>
          </div>
        </Card>
        <section className="grid gap-4 xl:grid-cols-2">
          <Card>
            <CardHeader title="Tabovi" />
            <div className="divide-y divide-[var(--border-subtle)] text-sm">
              {tabRows.map(({ icon: Icon, title, text }) => (
                <div key={title} className="flex gap-3 px-4 py-3" title={text}>
                  <div className="grid h-8 w-8 shrink-0 place-items-center rounded-[var(--radius-md)] bg-[var(--surface-2)] text-[var(--fg-muted)]">
                    <Icon className="h-4 w-4" />
                  </div>
                  <div>
                    <div className="font-semibold text-[var(--fg)]">{title}</div>
                    <div className="text-[var(--fg-muted)]">{text}</div>
                  </div>
                </div>
              ))}
            </div>
          </Card>

          <Card>
            <CardHeader title="Actionability" />
            <div className="space-y-3 px-4 py-4 text-sm text-[var(--fg-muted)]">
              <div className="flex flex-wrap gap-2">
                <Badge variant="green" title={ACTIONABILITY_HELP[0].text}>actionable now</Badge>
                <Badge variant="accent" title={ACTIONABILITY_HELP[1].text}>near actionable</Badge>
                <Badge variant="neutral" title={ACTIONABILITY_HELP[2].text}>watch</Badge>
                <Badge variant="yellow" title={ACTIONABILITY_HELP[3].text}>forming</Badge>
                <Badge variant="red" title={ACTIONABILITY_HELP[4].text}>extended too late</Badge>
              </div>
              <div className="grid gap-2 pt-1 sm:grid-cols-2">
                {ACTIONABILITY_HELP.map((item) => (
                  <div key={item.key} className="rounded border border-[var(--border)] bg-[var(--surface-2)] px-3 py-2" title={item.text}>
                    <div className="text-xs font-semibold text-[var(--fg)]">{item.label}</div>
                    <div className="text-xs text-[var(--fg-muted)]">{item.text}</div>
                  </div>
                ))}
              </div>
              <p>
                Actionable ne znaci automatski kupnja. Znaci da setup ima dovoljan trigger/confirmation da ga vrijedi
                odmah istraziti. Watch znaci da je priprema zanimljiva, ali jos cekas thrust, pivot close, RS potvrdu
                ili bolji risk/reward.
              </p>
              <p>
                Extended je korisna oznaka za pobjednike koje treba pratiti, ali najcesce nisu idealan prvi ulaz.
              </p>
            </div>
          </Card>
        </section>

        <Card>
          <CardHeader title="Swing Trade — pravila i izvori" />
          <div className="space-y-3 px-4 py-4 text-sm text-[var(--fg-muted)]">
            <p>Zaseban EOD pregled koristi puni registry dionica prije scanner prefiltera. Rezultati uključuju samo svježe opažanje odabrane sesije i potvrđenu vrstu dionice; broj svježih, zastarjelih, nedostajućih i nepotpunih povijesti prikazan je u Coverage. Nedostajuća metrika ostaje nedostupna.</p>
            <div className="grid gap-2 md:grid-cols-2">{SWING_PRESETS.map((preset) => <div key={preset.id} className="rounded border border-[var(--border)] bg-[var(--surface-2)] px-3 py-2"><p className="text-xs font-semibold text-[var(--fg)]">{preset.name}</p><p className="text-xs">{swingRuleDescription(preset.id)}</p></div>)}</div>
            <p>Početni pragovi cijena ≥ ${defaultSwingRules("rvol2_up").minPrice} i prosječan dollar volume prethodnih 20 sesija ≥ ${(defaultSwingRules("rvol2_up").minAvgDollarVolume20 / 1_000_000).toFixed(0)}M osobne su postavke ove aplikacije. Kellovi slajdovi navode cijenu &gt; $20 i prosječan share volume &gt; 500.000; dollar volume je druga mjera. Prilagodbe pragova i spremljeni preseti ostaju u pregledniku.</p>
            <p>RVOL dijeli volumen odabrane sesije s prosjekom prethodnih 20 završenih NYSE sesija, bez današnjeg volumena u nazivniku. YTD koristi posljednji NYSE close prethodne kalendarske godine. Beta računa 252 usklađena dnevna prinosa prema SPY-u i zahtijeva 253 uzastopna zajednička closea. Novi IPO bez te povijesti nema izmišljenu beta ili YTD vrijednost.</p>
            <p><a href={SWING_SOURCES.kell} target="_blank" rel="noreferrer" className="text-[var(--accent-strong)] underline">Oliver Kell — Stock Selection Webinar</a> · <a href={SWING_SOURCES.deepvue} target="_blank" rel="noreferrer" className="text-[var(--accent-strong)] underline">Deepvue — Bull Snorts Strong Move</a></p>
            <p>Swing rezultat je povod za pregled grafa. Otvaranje tickera ne stvara ulazni trigger ili stop ako izvorni trade plan za taj ticker nije dostupan.</p>
          </div>
        </Card>

        <Card>
          <CardHeader title="Setup kategorije" />
          <div className="grid gap-px bg-[var(--border-subtle)] text-sm md:grid-cols-2">
            {SETUP_HELP.map((item) => (
              <div key={item.key} className="bg-[var(--surface-1)] px-4 py-3" title={item.text}>
                <div className="font-semibold text-[var(--fg)]">{item.label}</div>
                <div className="text-[var(--fg-muted)]">{item.text}</div>
              </div>
            ))}
          </div>
        </Card>

        <Card>
          <CardHeader title="Score komponente" />
          <div className="grid gap-px bg-[var(--border-subtle)] text-sm md:grid-cols-2 lg:grid-cols-3">
            {SCORE_COMPONENTS.map((item) => (
              <div key={item.key} className="bg-[var(--surface-1)] px-4 py-3" title={item.text}>
                <div className="font-semibold text-[var(--fg)]">{item.label}</div>
                <div className="text-[var(--fg-muted)]">{item.text}</div>
              </div>
            ))}
          </div>
        </Card>

        <section className="grid gap-4 xl:grid-cols-2">
          <Card>
            <CardHeader title="Faze setupa" />
            <div className="divide-y divide-[var(--border-subtle)] text-sm">
              {phaseRows.map(([name, text]) => (
                <div key={name} className="px-4 py-3">
                  <div className="font-mono text-xs font-semibold text-[var(--accent-strong)]">{name}</div>
                  <div className="text-[var(--fg-muted)]">{text}</div>
                </div>
              ))}
            </div>
          </Card>

          <Card>
            <CardHeader title="Podaci i backtest" />
            <div className="space-y-3 px-4 py-4 text-sm text-[var(--fg-muted)]">
              <p>
                GitHub scan sprema EOD OHLCV i volumen s korekcijom za splitove, ali TradingView se može razlikovati zbog
                weekly agregacije, adjustmenta i provider pravila. Screenshot nije dovoljan razlog za mijenjanje
                thresholda; prvo gledamo raw feature vrijednosti.
              </p>
              <p>Market Stress prikazuje dostupnost, datum i izvor svakog inputa. Nedostajući HY ili procijenjena volatilnost ne znače potpuno potvrđen miran režim. ETF i Macro dio imaju vlastite datume izvora, odvojene od odabranog scana.</p>
              <p>Watchlists, review bilješke, crteži, screens i alert pravila spremaju se u ovom browseru. Osobni alerti automatski se provjeravaju dok je aplikacija otvorena; ručna provjera ostaje dostupna za odabrani snapshot. Napravi backup prije promjene uređaja ili brisanja browser podataka.</p>
              <p>
                Backtest trenutno koristi cache i ima survivorship caveat. Low-sample nalaze tretiraj kao ideje za
                pracenje, ne kao release-grade edge.
              </p>
              <div className="flex items-center gap-2 rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--surface-2)] px-3 py-2">
                <Gauge className="h-4 w-4 text-[var(--accent-strong)]" />
                <span>Najvazniji horizonti za kalibraciju su 3m i 6m; 1m je vise timing/noise diagnostic.</span>
              </div>
            </div>
          </Card>
        </section>
      </div>
    </div>
  );
}
