from __future__ import annotations

from pathlib import Path


def replace_once(path: str, old: str, new: str) -> None:
    file_path = Path(path)
    text = file_path.read_text(encoding="utf-8")
    if new in text:
        return
    if old not in text:
        raise RuntimeError(f"Expected integration anchor missing in {path}: {old[:120]!r}")
    file_path.write_text(text.replace(old, new, 1), encoding="utf-8")


# Detector: weekly structure becomes the authoritative invalidation. The old
# daily level remains available as a tactical/audit field.
replace_once(
    "src/stock_scout/setups/ma_cluster_volume_breakout.py",
    "from stock_scout.setups.base import SetupDetector, SetupResult\n",
    "from stock_scout.setups.base import SetupDetector, SetupResult\n"
    "from stock_scout.setups.weekly_structure import (\n"
    "    WeeklyStructuralStop,\n"
    "    derive_weekly_structural_stop,\n"
    ")\n",
)
replace_once(
    "src/stock_scout/setups/ma_cluster_volume_breakout.py",
    "    min_weekly_30w_slope_pct: float = -0.75\n"
    "    max_actionable_stop_distance_pct: float = 8.0\n",
    "    min_weekly_30w_slope_pct: float = -0.75\n"
    "    weekly_structure_lookback_weeks: int = 20\n"
    "    weekly_base_lookback_weeks: int = 8\n"
    "    weekly_pivot_left_weeks: int = 2\n"
    "    weekly_pivot_right_weeks: int = 1\n"
    "    weekly_min_support_gap_pct: float = 1.5\n"
    "    weekly_stop_buffer_pct: float = 0.5\n"
    "    weekly_stop_atr_fraction: float = 0.15\n"
    "    max_actionable_stop_distance_pct: float = 8.0\n",
)
replace_once(
    "src/stock_scout/setups/ma_cluster_volume_breakout.py",
    "                ma=ma,\n"
    "                weekly_30w_slope_pct=weekly_30w_slope_pct,\n",
    "                ma=ma,\n"
    "                weekly=weekly,\n"
    "                weekly_30w_slope_pct=weekly_30w_slope_pct,\n",
)
replace_once(
    "src/stock_scout/setups/ma_cluster_volume_breakout.py",
    "        current_close = float(close.iloc[-1])\n"
    "        cluster_top = float(breakout[\"cluster_top\"])\n"
    "        cluster_bottom = float(breakout[\"cluster_bottom\"])\n"
    "        extension_pct = (current_close - cluster_top) / cluster_top * 100.0\n"
    "        invalidation = max(0.01, min(cluster_bottom, float(breakout[\"breakout_low\"])) * 0.99)\n"
    "        stop_distance_pct = (current_close - invalidation) / current_close * 100.0\n",
    "        current_close = float(close.iloc[-1])\n"
    "        cluster_top = float(breakout[\"cluster_top\"])\n"
    "        cluster_bottom = float(breakout[\"cluster_bottom\"])\n"
    "        extension_pct = (current_close - cluster_top) / cluster_top * 100.0\n"
    "        entry_trigger = float(breakout[\"breakout_high\"]) * 1.001\n"
    "        daily_tactical_stop = max(\n"
    "            0.01, min(cluster_bottom, float(breakout[\"breakout_low\"])) * 0.99\n"
    "        )\n"
    "        weekly_stop = derive_weekly_structural_stop(\n"
    "            weekly,\n"
    "            reference_price=entry_trigger,\n"
    "            as_of=work.index[-1],\n"
    "            cutoff_date=breakout[\"row\"].name,\n"
    "            structure_lookback_weeks=self.cfg.weekly_structure_lookback_weeks,\n"
    "            base_lookback_weeks=self.cfg.weekly_base_lookback_weeks,\n"
    "            pivot_left_weeks=self.cfg.weekly_pivot_left_weeks,\n"
    "            pivot_right_weeks=self.cfg.weekly_pivot_right_weeks,\n"
    "            min_support_gap_pct=self.cfg.weekly_min_support_gap_pct,\n"
    "            stop_buffer_pct=self.cfg.weekly_stop_buffer_pct,\n"
    "            stop_atr_fraction=self.cfg.weekly_stop_atr_fraction,\n"
    "        )\n"
    "        invalidation = (\n"
    "            weekly_stop.stop_level if weekly_stop is not None else daily_tactical_stop\n"
    "        )\n"
    "        stop_distance_pct = (entry_trigger - invalidation) / entry_trigger * 100.0\n",
)
replace_once(
    "src/stock_scout/setups/ma_cluster_volume_breakout.py",
    "        result.trigger_level = round(float(breakout[\"breakout_high\"]) * 1.001, 2)\n",
    "        result.trigger_level = round(entry_trigger, 2)\n",
)
replace_once(
    "src/stock_scout/setups/ma_cluster_volume_breakout.py",
    "            rs_improving=rs_improving,\n"
    "            phase=phase,\n"
    "        )\n",
    "            rs_improving=rs_improving,\n"
    "            phase=phase,\n"
    "            weekly_stop=weekly_stop,\n"
    "            daily_tactical_stop=daily_tactical_stop,\n"
    "        )\n",
)
replace_once(
    "src/stock_scout/setups/ma_cluster_volume_breakout.py",
    "        if stop_distance_pct > self.cfg.max_actionable_stop_distance_pct:\n"
    "            result.warning_flags.append(\"ma_cluster_structural_stop_wide\")\n",
    "        if stop_distance_pct > self.cfg.max_actionable_stop_distance_pct:\n"
    "            result.warning_flags.append(\"ma_cluster_structural_stop_wide\")\n"
    "        if weekly_stop is None:\n"
    "            result.warning_flags.append(\"ma_cluster_weekly_structure_unavailable\")\n",
)
replace_once(
    "src/stock_scout/setups/ma_cluster_volume_breakout.py",
    "        work: pd.DataFrame,\n"
    "        ma: pd.DataFrame,\n"
    "        weekly_30w_slope_pct: float | None,\n",
    "        work: pd.DataFrame,\n"
    "        ma: pd.DataFrame,\n"
    "        weekly: pd.DataFrame,\n"
    "        weekly_30w_slope_pct: float | None,\n",
)
replace_once(
    "src/stock_scout/setups/ma_cluster_volume_breakout.py",
    "        invalidation = max(0.01, cluster_bottom * 0.98)\n"
    "        result.triggered = score >= self.cfg.min_trigger_score\n",
    "        entry_trigger = cluster_top * (1.0 + self.cfg.breakout_buffer_pct / 100.0)\n"
    "        daily_tactical_stop = max(0.01, cluster_bottom * 0.98)\n"
    "        weekly_stop = derive_weekly_structural_stop(\n"
    "            weekly,\n"
    "            reference_price=entry_trigger,\n"
    "            as_of=work.index[-1],\n"
    "            structure_lookback_weeks=self.cfg.weekly_structure_lookback_weeks,\n"
    "            base_lookback_weeks=self.cfg.weekly_base_lookback_weeks,\n"
    "            pivot_left_weeks=self.cfg.weekly_pivot_left_weeks,\n"
    "            pivot_right_weeks=self.cfg.weekly_pivot_right_weeks,\n"
    "            min_support_gap_pct=self.cfg.weekly_min_support_gap_pct,\n"
    "            stop_buffer_pct=self.cfg.weekly_stop_buffer_pct,\n"
    "            stop_atr_fraction=self.cfg.weekly_stop_atr_fraction,\n"
    "        )\n"
    "        invalidation = (\n"
    "            weekly_stop.stop_level if weekly_stop is not None else daily_tactical_stop\n"
    "        )\n"
    "        stop_distance_pct = (entry_trigger - invalidation) / entry_trigger * 100.0\n"
    "        result.triggered = score >= self.cfg.min_trigger_score\n",
)
replace_once(
    "src/stock_scout/setups/ma_cluster_volume_breakout.py",
    "        result.trigger_level = round(cluster_top * (1.0 + self.cfg.breakout_buffer_pct / 100.0), 2)\n",
    "        result.trigger_level = round(entry_trigger, 2)\n",
)
replace_once(
    "src/stock_scout/setups/ma_cluster_volume_breakout.py",
    "            \"weekly_30w_slope_pct\": round(weekly_30w_slope_pct, 2) if weekly_30w_slope_pct is not None else None,\n"
    "            \"rs_improving\": rs_improving,\n",
    "            \"weekly_30w_slope_pct\": round(weekly_30w_slope_pct, 2) if weekly_30w_slope_pct is not None else None,\n"
    "            \"daily_tactical_stop_level\": round(daily_tactical_stop, 4),\n"
    "            \"weekly_structural_stop_level\": round(weekly_stop.stop_level, 4) if weekly_stop is not None else None,\n"
    "            \"weekly_structural_support_level\": round(weekly_stop.support_level, 4) if weekly_stop is not None else None,\n"
    "            \"weekly_structural_support_source\": weekly_stop.support_source if weekly_stop is not None else None,\n"
    "            \"weekly_structural_support_week\": weekly_stop.support_week if weekly_stop is not None else None,\n"
    "            \"weekly_structural_stop_distance_pct\": round(stop_distance_pct, 2),\n"
    "            \"weekly_atr14\": round(weekly_stop.weekly_atr14, 4) if weekly_stop is not None and weekly_stop.weekly_atr14 is not None else None,\n"
    "            \"weekly_ema10\": round(weekly_stop.weekly_ema10, 4) if weekly_stop is not None and weekly_stop.weekly_ema10 is not None else None,\n"
    "            \"weekly_sma30\": round(weekly_stop.weekly_sma30, 4) if weekly_stop is not None and weekly_stop.weekly_sma30 is not None else None,\n"
    "            \"rs_improving\": rs_improving,\n",
)
replace_once(
    "src/stock_scout/setups/ma_cluster_volume_breakout.py",
    "            \"ma_cluster_width_pct\": cluster_width_pct,\n"
    "        }\n",
    "            \"ma_cluster_width_pct\": cluster_width_pct,\n"
    "            \"stop_distance_pct\": stop_distance_pct,\n"
    "            \"weekly_structural_support_level\": weekly_stop.support_level if weekly_stop is not None else None,\n"
    "        }\n",
)
replace_once(
    "src/stock_scout/setups/ma_cluster_volume_breakout.py",
    "        if not trend_ok:\n"
    "            result.warning_flags.append(\"ma_cluster_long_term_trend_weak\")\n"
    "        return result\n\n"
    "    def _tightness_score",
    "        if not trend_ok:\n"
    "            result.warning_flags.append(\"ma_cluster_long_term_trend_weak\")\n"
    "        if weekly_stop is None:\n"
    "            result.warning_flags.append(\"ma_cluster_weekly_structure_unavailable\")\n"
    "        return result\n\n"
    "    def _tightness_score",
)
replace_once(
    "src/stock_scout/setups/ma_cluster_volume_breakout.py",
    "        rs_improving: bool,\n"
    "        phase: str,\n"
    "    ) -> dict[str, float | str | bool | None]:\n",
    "        rs_improving: bool,\n"
    "        phase: str,\n"
    "        weekly_stop: WeeklyStructuralStop | None,\n"
    "        daily_tactical_stop: float,\n"
    "    ) -> dict[str, float | str | bool | None]:\n",
)
replace_once(
    "src/stock_scout/setups/ma_cluster_volume_breakout.py",
    "            \"structural_stop_distance_pct\": round(stop_distance_pct, 2),\n"
    "            \"daily_sma200_slope_pct\": round(sma200_slope_pct, 2) if sma200_slope_pct is not None else None,\n",
    "            \"structural_stop_distance_pct\": round(stop_distance_pct, 2),\n"
    "            \"daily_tactical_stop_level\": round(daily_tactical_stop, 4),\n"
    "            \"weekly_structural_stop_level\": round(weekly_stop.stop_level, 4) if weekly_stop is not None else None,\n"
    "            \"weekly_structural_support_level\": round(weekly_stop.support_level, 4) if weekly_stop is not None else None,\n"
    "            \"weekly_structural_support_source\": weekly_stop.support_source if weekly_stop is not None else None,\n"
    "            \"weekly_structural_support_week\": weekly_stop.support_week if weekly_stop is not None else None,\n"
    "            \"weekly_atr14\": round(weekly_stop.weekly_atr14, 4) if weekly_stop is not None and weekly_stop.weekly_atr14 is not None else None,\n"
    "            \"weekly_ema10\": round(weekly_stop.weekly_ema10, 4) if weekly_stop is not None and weekly_stop.weekly_ema10 is not None else None,\n"
    "            \"weekly_sma30\": round(weekly_stop.weekly_sma30, 4) if weekly_stop is not None and weekly_stop.weekly_sma30 is not None else None,\n"
    "            \"daily_sma200_slope_pct\": round(sma200_slope_pct, 2) if sma200_slope_pct is not None else None,\n",
)

# Config schema: expose the weekly structural-stop controls.
replace_once(
    "src/stock_scout/config/schema.py",
    "    min_weekly_30w_slope_pct: float = -0.75\n"
    "    max_actionable_stop_distance_pct: float = 8.0\n",
    "    min_weekly_30w_slope_pct: float = -0.75\n"
    "    weekly_structure_lookback_weeks: int = 20\n"
    "    weekly_base_lookback_weeks: int = 8\n"
    "    weekly_pivot_left_weeks: int = 2\n"
    "    weekly_pivot_right_weeks: int = 1\n"
    "    weekly_min_support_gap_pct: float = 1.5\n"
    "    weekly_stop_buffer_pct: float = 0.5\n"
    "    weekly_stop_atr_fraction: float = 0.15\n"
    "    max_actionable_stop_distance_pct: float = 8.0\n",
)

# Weekly chart: explicitly display the source support and its buffered stop.
replace_once(
    "web/src/components/TickerChart.tsx",
    "  structuralInvalidationLevel?: number | null;\n",
    "  structuralInvalidationLevel?: number | null;\n"
    "  weeklyMode?: boolean;\n"
    "  weeklySupportLevel?: number | null;\n"
    "  weeklyStructuralStopLevel?: number | null;\n",
)
replace_once(
    "web/src/components/TickerChart.tsx",
    "  structuralInvalidationLevel,\n"
    "  logScale,\n",
    "  structuralInvalidationLevel,\n"
    "  weeklyMode,\n"
    "  weeklySupportLevel,\n"
    "  weeklyStructuralStopLevel,\n"
    "  logScale,\n",
)
replace_once(
    "web/src/components/TickerChart.tsx",
    "    if (\n"
    "      accumulationOverlay?.baseHigh != null &&\n",
    "    if (\n"
    "      weeklyMode &&\n"
    "      weeklySupportLevel != null &&\n"
    "      isFinite(weeklySupportLevel) &&\n"
    "      isStructuralLevelInChartRange(weeklySupportLevel, cleanBars)\n"
    "    ) {\n"
    "      priceLinesRef.current.push(\n"
    "        candles.createPriceLine({\n"
    "          price: weeklySupportLevel,\n"
    "          color: \"#4f8cff\",\n"
    "          lineWidth: 1,\n"
    "          lineStyle: 2,\n"
    "          axisLabelVisible: true,\n"
    "          title: \"weekly support\",\n"
    "        })\n"
    "      );\n"
    "    }\n"
    "    const weeklyStopMatchesStructure =\n"
    "      weeklyStructuralStopLevel != null &&\n"
    "      structuralInvalidationLevel != null &&\n"
    "      Number.isFinite(weeklyStructuralStopLevel) &&\n"
    "      Number.isFinite(structuralInvalidationLevel) &&\n"
    "      Math.abs(weeklyStructuralStopLevel - structuralInvalidationLevel) <=\n"
    "        Math.max(0.001, Math.abs(weeklyStructuralStopLevel) * 0.0001);\n"
    "    if (\n"
    "      weeklyMode &&\n"
    "      weeklyStructuralStopLevel != null &&\n"
    "      isFinite(weeklyStructuralStopLevel) &&\n"
    "      !weeklyStopMatchesStructure &&\n"
    "      isStructuralLevelInChartRange(weeklyStructuralStopLevel, cleanBars)\n"
    "    ) {\n"
    "      priceLinesRef.current.push(\n"
    "        candles.createPriceLine({\n"
    "          price: weeklyStructuralStopLevel,\n"
    "          color: \"#e15050\",\n"
    "          lineWidth: 1,\n"
    "          lineStyle: 1,\n"
    "          axisLabelVisible: true,\n"
    "          title: \"weekly structural stop\",\n"
    "        })\n"
    "      );\n"
    "    }\n"
    "    if (\n"
    "      accumulationOverlay?.baseHigh != null &&\n",
)
replace_once(
    "web/src/components/TickerChart.tsx",
    "  }, [bars, triggerLevel, tacticalStopLevel, structuralInvalidationLevel, logScale, rsLine, emaCrossBarsSince, accumulationOverlay]);\n",
    "  }, [bars, triggerLevel, tacticalStopLevel, structuralInvalidationLevel, weeklyMode, weeklySupportLevel, weeklyStructuralStopLevel, logScale, rsLine, emaCrossBarsSince, accumulationOverlay]);\n",
)

replace_once(
    "web/src/components/TickerDetail.tsx",
    "  const num = (v: unknown) => (typeof v === \"number\" && isFinite(v) ? v : null);\n",
    "  const num = (v: unknown) => (typeof v === \"number\" && isFinite(v) ? v : null);\n"
    "  const maClusterSetup = setups?.ma_cluster_volume_breakout;\n"
    "  const maClusterRaw = maClusterSetup?.raw_features ?? {};\n"
    "  const weeklySupportLevel = num(maClusterRaw.weekly_structural_support_level);\n"
    "  const weeklyStructuralStopLevel = num(maClusterRaw.weekly_structural_stop_level);\n",
)
replace_once(
    "web/src/components/TickerDetail.tsx",
    "                structuralInvalidationLevel={structuralInvalidation}\n"
    "                logScale={logScale}\n",
    "                structuralInvalidationLevel={structuralInvalidation}\n"
    "                weeklyMode={weekly}\n"
    "                weeklySupportLevel={weeklySupportLevel}\n"
    "                weeklyStructuralStopLevel={weeklyStructuralStopLevel}\n"
    "                logScale={logScale}\n",
)
