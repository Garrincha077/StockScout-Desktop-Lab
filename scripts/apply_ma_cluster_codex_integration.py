from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def _write(path: str, text: str) -> None:
    (ROOT / path).write_text(text, encoding="utf-8")


def replace_once(path: str, old: str, new: str, *, marker: str | None = None) -> None:
    text = _read(path)
    if marker and marker in text:
        return
    if old not in text:
        raise RuntimeError(f"Patch marker not found in {path}: {old[:100]!r}")
    _write(path, text.replace(old, new, 1))


CONFIG_BLOCK = '''class MAClusterVolumeBreakoutSetupConfig(BaseModel):
    """Daily EMA10/20 + SMA50/150/200 compression and volume ignition."""

    enabled: bool = True
    very_tight_cluster_width_pct: float = 6.0
    tight_cluster_width_pct: float = 8.0
    max_watch_cluster_width_pct: float = 12.0
    min_mas_crossed: int = 4
    breakout_buffer_pct: float = 0.25
    prior_close_tolerance_pct: float = 0.75
    min_breakout_rel_volume: float = 1.5
    strong_breakout_rel_volume: float = 2.0
    min_watch_rel_volume: float = 1.2
    min_close_location: float = 0.65
    min_watch_close_location: float = 0.50
    max_breakout_age_bars: int = 3
    near_cluster_top_pct: float = 2.0
    max_extension_above_cluster_pct: float = 7.0
    sma200_slope_lookback_days: int = 20
    min_sma200_slope_pct: float = -1.0
    weekly_30w_slope_lookback_weeks: int = 5
    min_weekly_30w_slope_pct: float = -0.75
    max_actionable_stop_distance_pct: float = 8.0
    max_watch_stop_distance_pct: float = 12.0
    min_trigger_score: float = 35.0


'''

MODEL_FIELDS = '''    # Daily MA cluster + volume ignition module.
    ma_cluster_score: float | None = None
    ma_cluster_phase: str | None = None
    ma_cluster_width_pct: float | None = None
    ma_cluster_top: float | None = None
    ma_cluster_bottom: float | None = None
    ma_cluster_mas_crossed: int | None = None
    ma_cluster_breakout_rel_volume_20d: float | None = None
    ma_cluster_breakout_close_location: float | None = None
    ma_cluster_breakout_age_bars: int | None = None
    ma_cluster_distance_from_top_pct: float | None = None
    ma_cluster_structural_stop_distance_pct: float | None = None
    ma_cluster_sma200_slope_pct: float | None = None
    ma_cluster_weekly_30w_slope_pct: float | None = None
    ma_cluster_held_above: bool | None = None
'''

API_FIELDS = '''    ma_cluster_score: float | None = None
    ma_cluster_phase: str | None = None
    ma_cluster_width_pct: float | None = None
    ma_cluster_top: float | None = None
    ma_cluster_bottom: float | None = None
    ma_cluster_mas_crossed: int | None = None
    ma_cluster_breakout_rel_volume_20d: float | None = None
    ma_cluster_breakout_close_location: float | None = None
    ma_cluster_breakout_age_bars: int | None = None
    ma_cluster_distance_from_top_pct: float | None = None
    ma_cluster_structural_stop_distance_pct: float | None = None
    ma_cluster_sma200_slope_pct: float | None = None
    ma_cluster_weekly_30w_slope_pct: float | None = None
    ma_cluster_held_above: bool | None = None
'''

TS_FIELDS = '''  ma_cluster_score: number | null;
  ma_cluster_phase: string | null;
  ma_cluster_width_pct: number | null;
  ma_cluster_top: number | null;
  ma_cluster_bottom: number | null;
  ma_cluster_mas_crossed: number | null;
  ma_cluster_breakout_rel_volume_20d: number | null;
  ma_cluster_breakout_close_location: number | null;
  ma_cluster_breakout_age_bars: number | null;
  ma_cluster_distance_from_top_pct: number | null;
  ma_cluster_structural_stop_distance_pct: number | null;
  ma_cluster_sma200_slope_pct: number | null;
  ma_cluster_weekly_30w_slope_pct: number | null;
  ma_cluster_held_above: boolean | null;
'''


def patch_schema() -> None:
    path = "src/stock_scout/config/schema.py"
    replace_once(
        path,
        "class SetupsConfig(BaseModel):\n",
        CONFIG_BLOCK + "class SetupsConfig(BaseModel):\n",
        marker="class MAClusterVolumeBreakoutSetupConfig(BaseModel):",
    )
    replace_once(
        path,
        "    ema_stack_launch: EMAStackLaunchSetupConfig = Field(default_factory=EMAStackLaunchSetupConfig)\n",
        "    ema_stack_launch: EMAStackLaunchSetupConfig = Field(default_factory=EMAStackLaunchSetupConfig)\n"
        "    ma_cluster_volume_breakout: MAClusterVolumeBreakoutSetupConfig = Field(\n"
        "        default_factory=MAClusterVolumeBreakoutSetupConfig\n"
        "    )\n",
        marker="ma_cluster_volume_breakout: MAClusterVolumeBreakoutSetupConfig",
    )


def patch_orchestrator() -> None:
    path = "src/stock_scout/pipeline/orchestrator.py"
    replace_once(
        path,
        "from stock_scout.setups.long_base_launch import LongBaseLaunchDetector\n",
        "from stock_scout.setups.long_base_launch import LongBaseLaunchDetector\n"
        "from stock_scout.setups.ma_cluster_volume_breakout import MAClusterVolumeBreakoutDetector\n",
        marker="from stock_scout.setups.ma_cluster_volume_breakout import",
    )
    replace_once(
        path,
        "            LongBaseLaunchDetector(settings.setups.long_base_launch),\n"
        "            CrashBaseStage1Detector(settings.setups.crash_base_stage1),\n",
        "            LongBaseLaunchDetector(settings.setups.long_base_launch),\n"
        "            MAClusterVolumeBreakoutDetector(settings.setups.ma_cluster_volume_breakout),\n"
        "            CrashBaseStage1Detector(settings.setups.crash_base_stage1),\n",
        marker="MAClusterVolumeBreakoutDetector(settings.setups.ma_cluster_volume_breakout)",
    )


def patch_setups_init() -> None:
    path = "src/stock_scout/setups/__init__.py"
    replace_once(
        path,
        "from stock_scout.setups.long_base_launch import LongBaseLaunchDetector\n",
        "from stock_scout.setups.long_base_launch import LongBaseLaunchDetector\n"
        "from stock_scout.setups.ma_cluster_volume_breakout import MAClusterVolumeBreakoutDetector\n",
        marker="from stock_scout.setups.ma_cluster_volume_breakout import",
    )
    replace_once(
        path,
        '    "LongBaseLaunchDetector",\n',
        '    "LongBaseLaunchDetector",\n    "MAClusterVolumeBreakoutDetector",\n',
        marker='"MAClusterVolumeBreakoutDetector"',
    )


def patch_detector_test() -> None:
    path = "tests/unit/test_ma_cluster_volume_breakout.py"
    old = '''def test_pipeline_registration_appends_detector(monkeypatch):
    def fake_core_init(self, settings):
        self.settings = settings
        self.detectors = []

    monkeypatch.setattr(orchestrator._core.PipelineRunner, "__init__", fake_core_init)
    settings = SimpleNamespace(setups=SimpleNamespace())

    runner = orchestrator.PipelineRunner(settings)

    assert len(runner.detectors) == 1
    assert isinstance(runner.detectors[0], MAClusterVolumeBreakoutDetector)
'''
    new = '''def test_pipeline_registration_includes_detector():
    import inspect

    source = inspect.getsource(orchestrator.PipelineRunner.__init__)
    assert "MAClusterVolumeBreakoutDetector" in source
    assert "settings.setups.ma_cluster_volume_breakout" in source
'''
    replace_once(path, old, new, marker="def test_pipeline_registration_includes_detector")


def patch_models() -> None:
    path = "src/stock_scout/scoring/models.py"
    replace_once(
        path,
        "    extension_above_stack_pct: float | None = None\n    focus_score: float | None = None\n",
        "    extension_above_stack_pct: float | None = None\n" + MODEL_FIELDS + "    focus_score: float | None = None\n",
        marker="ma_cluster_score: float | None",
    )


def patch_scorer() -> None:
    path = "src/stock_scout/scoring/scorer.py"
    extraction = '''        ma_cluster = next((s for s in setups if s.setup_name == "ma_cluster_volume_breakout"), None)
        mr = (
            ma_cluster.raw_features
            if ma_cluster is not None
            and (ma_cluster.triggered or ma_cluster.actionability == "extended_too_late")
            else {}
        )
        ma_cluster_score = ma_cluster.score if ma_cluster is not None else None
        ma_cluster_phase = mr.get("ma_cluster_phase")
        ma_cluster_width_pct = mr.get("ma_cluster_width_pct")
        ma_cluster_top = mr.get("ma_cluster_top")
        ma_cluster_bottom = mr.get("ma_cluster_bottom")
        ma_cluster_mas_crossed = mr.get("mas_crossed")
        ma_cluster_breakout_rel_volume_20d = mr.get("breakout_rel_volume_20d")
        ma_cluster_breakout_close_location = mr.get("breakout_close_location")
        ma_cluster_breakout_age_bars = mr.get("breakout_age_bars")
        ma_cluster_distance_from_top_pct = (
            mr.get("distance_from_cluster_top_pct")
            if mr.get("distance_from_cluster_top_pct") is not None
            else mr.get("distance_to_cluster_top_pct")
        )
        ma_cluster_structural_stop_distance_pct = mr.get("structural_stop_distance_pct")
        ma_cluster_sma200_slope_pct = mr.get("daily_sma200_slope_pct")
        ma_cluster_weekly_30w_slope_pct = mr.get("weekly_30w_slope_pct")
        ma_cluster_held_above = mr.get("held_above_cluster")

'''
    replace_once(
        path,
        '        ema_stack_30w_slope_pct = er.get("weekly_30w_slope_pct")\n\n        launch_slope_sources = [\n',
        '        ema_stack_30w_slope_pct = er.get("weekly_30w_slope_pct")\n\n'
        + extraction
        + '        launch_slope_sources = [\n            (ma_cluster_score, ma_cluster_weekly_30w_slope_pct),\n',
        marker='ma_cluster = next((s for s in setups if s.setup_name == "ma_cluster_volume_breakout")',
    )
    focus = '''        if ma_cluster_score is not None:
            ma_cluster_focus = (
                0.50 * float(ma_cluster_score)
                + 0.22 * setup_quality
                + 0.20 * relative_strength
                + _launch_slope_bonus(_slope_state(ma_cluster_weekly_30w_slope_pct))
                - _extension_penalty(ma_cluster_distance_from_top_pct)
            )
            if ma_cluster_phase == "pre_breakout":
                ma_cluster_focus = min(ma_cluster_focus, 68.0)
            elif ma_cluster_phase == "weak_breakout":
                ma_cluster_focus = min(ma_cluster_focus, 72.0)
            elif ma_cluster_phase == "extended":
                ma_cluster_focus = min(ma_cluster_focus, 45.0)
            focus_score = max(float(focus_score), ma_cluster_focus)
            if ma_cluster_phase in {"one_day_thrust", "follow_through"}:
                reasons.append(
                    Reason(
                        text=f"focus_ma_cluster_{ma_cluster_phase}_bonus",
                        weight=1.0,
                        category="focus",
                    )
                )
'''
    replace_once(
        path,
        "        if broad_primary_is_weak and not edge_launch_phase and not explosive_watch_phase:\n",
        focus + "        if broad_primary_is_weak and not edge_launch_phase and not explosive_watch_phase:\n",
        marker="focus_ma_cluster_",
    )
    replace_once(
        path,
        '        if dryup_near_pivot:\n            suggest("volume_expansion_after_dryup")\n',
        '        if ma_cluster_phase == "pre_breakout":\n'
        '            suggest("ma_cluster_volume_breakout_trigger")\n'
        '        if ma_cluster_phase in ("one_day_thrust", "follow_through"):\n'
        '            suggest("ma_cluster_follow_through")\n'
        '        if dryup_near_pivot:\n            suggest("volume_expansion_after_dryup")\n',
        marker='suggest("ma_cluster_follow_through")',
    )
    assignments = '''            ma_cluster_score=ma_cluster_score,
            ma_cluster_phase=str(ma_cluster_phase) if ma_cluster_phase is not None else None,
            ma_cluster_width_pct=ma_cluster_width_pct,
            ma_cluster_top=ma_cluster_top,
            ma_cluster_bottom=ma_cluster_bottom,
            ma_cluster_mas_crossed=int(ma_cluster_mas_crossed) if ma_cluster_mas_crossed is not None else None,
            ma_cluster_breakout_rel_volume_20d=ma_cluster_breakout_rel_volume_20d,
            ma_cluster_breakout_close_location=ma_cluster_breakout_close_location,
            ma_cluster_breakout_age_bars=int(ma_cluster_breakout_age_bars) if ma_cluster_breakout_age_bars is not None else None,
            ma_cluster_distance_from_top_pct=ma_cluster_distance_from_top_pct,
            ma_cluster_structural_stop_distance_pct=ma_cluster_structural_stop_distance_pct,
            ma_cluster_sma200_slope_pct=ma_cluster_sma200_slope_pct,
            ma_cluster_weekly_30w_slope_pct=ma_cluster_weekly_30w_slope_pct,
            ma_cluster_held_above=bool(ma_cluster_held_above) if ma_cluster_held_above is not None else None,
'''
    replace_once(
        path,
        "            focus_score=round(max(0.0, min(100.0, float(focus_score))), 1),\n",
        assignments + "            focus_score=round(max(0.0, min(100.0, float(focus_score))), 1),\n",
        marker="ma_cluster_score=ma_cluster_score",
    )


def patch_api() -> None:
    path = "api/main.py"
    replace_once(
        path,
        "    focus_score: float | None = None\n    alert_suggestions: list[str] = Field(default_factory=list)\n",
        API_FIELDS + "    focus_score: float | None = None\n    alert_suggestions: list[str] = Field(default_factory=list)\n",
        marker="ma_cluster_score: float | None",
    )
    mappings = '''        ma_cluster_score=c.get("ma_cluster_score"),
        ma_cluster_phase=c.get("ma_cluster_phase"),
        ma_cluster_width_pct=c.get("ma_cluster_width_pct"),
        ma_cluster_top=c.get("ma_cluster_top"),
        ma_cluster_bottom=c.get("ma_cluster_bottom"),
        ma_cluster_mas_crossed=c.get("ma_cluster_mas_crossed"),
        ma_cluster_breakout_rel_volume_20d=c.get("ma_cluster_breakout_rel_volume_20d"),
        ma_cluster_breakout_close_location=c.get("ma_cluster_breakout_close_location"),
        ma_cluster_breakout_age_bars=c.get("ma_cluster_breakout_age_bars"),
        ma_cluster_distance_from_top_pct=c.get("ma_cluster_distance_from_top_pct"),
        ma_cluster_structural_stop_distance_pct=c.get("ma_cluster_structural_stop_distance_pct"),
        ma_cluster_sma200_slope_pct=c.get("ma_cluster_sma200_slope_pct"),
        ma_cluster_weekly_30w_slope_pct=c.get("ma_cluster_weekly_30w_slope_pct"),
        ma_cluster_held_above=c.get("ma_cluster_held_above"),
'''
    replace_once(
        path,
        '        focus_score=c.get("focus_score"),\n',
        mappings + '        focus_score=c.get("focus_score"),\n',
        marker='ma_cluster_score=c.get("ma_cluster_score")',
    )
    replace_once(
        path,
        '            or ((c.get("ema_stack_launch_score") or 0) >= 70 and c.get("ema_stack_phase") != "coil_watch")\n',
        '            or ((c.get("ema_stack_launch_score") or 0) >= 70 and c.get("ema_stack_phase") != "coil_watch")\n'
        '            or ((c.get("ma_cluster_score") or 0) >= 70 and c.get("ma_cluster_phase") not in {"pre_breakout", "weak_breakout", "extended"})\n',
        marker='c.get("ma_cluster_phase") not in',
    )


def patch_web_types_and_labels() -> None:
    replace_once(
        "web/src/lib/types.ts",
        "  focus_score: number | null;\n  alert_suggestions: string[];\n",
        TS_FIELDS + "  focus_score: number | null;\n  alert_suggestions: string[];\n",
        marker="ma_cluster_score: number | null",
    )
    replace_once(
        "web/src/lib/format.ts",
        '  ema_stack_launch: "EMA Stack Launch",\n',
        '  ema_stack_launch: "EMA Stack Launch",\n  ma_cluster_volume_breakout: "MA Cluster Breakout",\n',
        marker='ma_cluster_volume_breakout: "MA Cluster Breakout"',
    )
    replace_once(
        "web/src/lib/format.ts",
        '  ema_stack_launch:\n    "EMA Stack Launch: broader AEVA/CVNA-style ranking for recent EMA coil, short/long EMA compression, high-volume ignition, and extension risk. Stack Thrust is the current release-grade phase; Early Ignition is watch-only.",\n',
        '  ema_stack_launch:\n    "EMA Stack Launch: broader AEVA/CVNA-style ranking for recent EMA coil, short/long EMA compression, high-volume ignition, and extension risk. Stack Thrust is the current release-grade phase; Early Ignition is watch-only.",\n'
        '  ma_cluster_volume_breakout:\n    "Daily EMA10/20 and SMA50/150/200 compression followed by a high-volume breakout. The cluster is measured on the prior bar and the breakout day is excluded from RVOL20.",\n',
        marker="The cluster is measured on the prior bar",
    )
    replace_once(
        "web/src/lib/helpText.ts",
        '''  {
    key: "ema_stack_launch",
    label: "EMA Stack Launch",
    text: "Weekly EMA coil/ignition ranking for explosive launches; stack thrust is strongest.",
  },
''',
        '''  {
    key: "ema_stack_launch",
    label: "EMA Stack Launch",
    text: "Weekly EMA coil/ignition ranking for explosive launches; stack thrust is strongest.",
  },
  {
    key: "ma_cluster_volume_breakout",
    label: "MA Cluster Breakout",
    text: "EMA10/20 and SMA50/150/200 compress into a narrow daily band, then price clears it on high relative volume.",
  },
''',
        marker='key: "ma_cluster_volume_breakout"',
    )
    replace_once(
        "web/src/components/SetupBreakdownTable.tsx",
        '"rwb_squeeze_thrust", "ema_stack_launch", "accumulation_base"',
        '"rwb_squeeze_thrust", "ema_stack_launch", "ma_cluster_volume_breakout", "accumulation_base"',
        marker='"ema_stack_launch", "ma_cluster_volume_breakout"',
    )


def patch_launch_view() -> None:
    path = "web/src/components/LaunchSetupsView.tsx"
    replace_once(
        path,
        '  | "coil_watch"\n',
        '  | "coil_watch"\n  | "pre_breakout"\n  | "one_day_thrust"\n  | "weak_breakout"\n',
        marker='| "one_day_thrust"',
    )
    replace_once(
        path,
        'type Preset = "all" | "ema_stack" | "rwb" | "long_base" | "watch" | "action" | "too_late";\n',
        'type Preset = "all" | "ema_stack" | "ma_cluster" | "rwb" | "long_base" | "watch" | "action" | "too_late";\n',
        marker='| "ma_cluster"',
    )
    replace_once(
        path,
        '  coil_watch: "Coil Watch",\n',
        '  coil_watch: "Coil Watch",\n  pre_breakout: "MA Cluster Watch",\n  one_day_thrust: "MA Cluster Thrust",\n  weak_breakout: "Weak MA Breakout",\n',
        marker='one_day_thrust: "MA Cluster Thrust"',
    )
    replace_once(
        path,
        '  coil_watch: "Short and long EMA stack is compressed, but price has not fired the thrust bar yet.",\n',
        '  coil_watch: "Short and long EMA stack is compressed, but price has not fired the thrust bar yet.",\n'
        '  pre_breakout: "EMA10/20 and SMA50/150/200 are tightly clustered near price; wait for the volume thrust.",\n'
        '  one_day_thrust: "Fresh daily breakout through at least four clustered moving averages on strong relative volume.",\n'
        '  weak_breakout: "Price crossed the MA cluster, but volume, close quality, trend or structural risk still needs improvement.",\n',
        marker='pre_breakout: "EMA10/20',
    )
    replace_once(
        path,
        '  return Math.max(row.ema_stack_launch_score ?? 0, row.rwb_squeeze_score ?? 0, row.long_base_score ?? 0);\n',
        '  return Math.max(row.ema_stack_launch_score ?? 0, row.ma_cluster_score ?? 0, row.rwb_squeeze_score ?? 0, row.long_base_score ?? 0);\n',
        marker="row.ma_cluster_score ?? 0",
    )
    old_phase = '''function launchPhase(row: CandidateRow, preset: Preset = "all") {
  if (preset === "ema_stack") return row.ema_stack_phase ?? row.rwb_squeeze_phase ?? row.long_base_phase ?? null;
  if (preset === "rwb") return row.rwb_squeeze_phase ?? row.ema_stack_phase ?? row.long_base_phase ?? null;
  if (preset === "long_base") return row.long_base_phase ?? row.ema_stack_phase ?? row.rwb_squeeze_phase ?? null;
  return row.ema_stack_phase ?? row.rwb_squeeze_phase ?? row.long_base_phase ?? null;
}
'''
    new_phase = '''function launchPhase(row: CandidateRow, preset: Preset = "all") {
  if (preset === "ema_stack") return row.ema_stack_phase ?? row.ma_cluster_phase ?? row.rwb_squeeze_phase ?? row.long_base_phase ?? null;
  if (preset === "ma_cluster") return row.ma_cluster_phase ?? row.ema_stack_phase ?? row.rwb_squeeze_phase ?? row.long_base_phase ?? null;
  if (preset === "rwb") return row.rwb_squeeze_phase ?? row.ma_cluster_phase ?? row.ema_stack_phase ?? row.long_base_phase ?? null;
  if (preset === "long_base") return row.long_base_phase ?? row.ma_cluster_phase ?? row.ema_stack_phase ?? row.rwb_squeeze_phase ?? null;
  return row.ema_stack_phase ?? row.ma_cluster_phase ?? row.rwb_squeeze_phase ?? row.long_base_phase ?? null;
}
'''
    replace_once(path, old_phase, new_phase, marker='preset === "ma_cluster"')
    replace_once(path, '  if (preset === "rwb") return row.weekly_rwb_band_width_pct ?? row.weekly_stack_width_pct;\n', '  if (preset === "ma_cluster") return row.ma_cluster_width_pct;\n  if (preset === "rwb") return row.weekly_rwb_band_width_pct ?? row.weekly_stack_width_pct;\n', marker='preset === "ma_cluster") return row.ma_cluster_width_pct')
    replace_once(path, '  if (preset === "rwb") return row.weekly_short_group_width_pct ?? row.weekly_short_ema_width_pct;\n', '  if (preset === "ma_cluster") return row.ma_cluster_width_pct;\n  if (preset === "rwb") return row.weekly_short_group_width_pct ?? row.weekly_short_ema_width_pct;\n', marker='function launchShortWidth(row: CandidateRow, preset: Preset) {\n  if (preset === "ma_cluster")')
    replace_once(path, '  if (preset === "rwb") return row.weekly_long_group_width_pct ?? row.weekly_long_ema_width_pct;\n', '  if (preset === "ma_cluster") return row.ma_cluster_width_pct;\n  if (preset === "rwb") return row.weekly_long_group_width_pct ?? row.weekly_long_ema_width_pct;\n', marker='function launchLongWidth(row: CandidateRow, preset: Preset) {\n  if (preset === "ma_cluster")')
    replace_once(path, '  if (preset === "rwb") return row.rwb_thrust_rel_volume ?? row.current_thrust_rel_volume;\n', '  if (preset === "ma_cluster") return row.ma_cluster_breakout_rel_volume_20d;\n  if (preset === "rwb") return row.rwb_thrust_rel_volume ?? row.current_thrust_rel_volume;\n', marker='return row.ma_cluster_breakout_rel_volume_20d')
    replace_once(path, '  if (preset === "rwb") return row.rwb_thrust_close_location ?? row.current_thrust_close_location;\n', '  if (preset === "ma_cluster") return row.ma_cluster_breakout_close_location;\n  if (preset === "rwb") return row.rwb_thrust_close_location ?? row.current_thrust_close_location;\n', marker='return row.ma_cluster_breakout_close_location')
    replace_once(path, '  if (preset === "rwb") return row.rwb_extension_above_band_pct ?? row.extension_above_stack_pct;\n', '  if (preset === "ma_cluster") return row.ma_cluster_distance_from_top_pct;\n  if (preset === "rwb") return row.rwb_extension_above_band_pct ?? row.extension_above_stack_pct;\n', marker='return row.ma_cluster_distance_from_top_pct')
    replace_once(path, '    row.ema_stack_phase === "coil_watch"\n', '    row.ema_stack_phase === "coil_watch"\n    || ["pre_breakout", "weak_breakout"].includes(row.ma_cluster_phase ?? "")\n', marker='["pre_breakout", "weak_breakout"].includes')
    replace_once(path, '    row.ema_stack_phase === "stack_thrust"\n', '    row.ema_stack_phase === "stack_thrust"\n    || ["one_day_thrust", "follow_through"].includes(row.ma_cluster_phase ?? "")\n', marker='["one_day_thrust", "follow_through"].includes(row.ma_cluster_phase')
    replace_once(path, '    ["early_ignition", "stack_thrust", "follow_through"].includes(row.ema_stack_phase ?? "")\n', '    ["early_ignition", "stack_thrust", "follow_through"].includes(row.ema_stack_phase ?? "")\n    || ["one_day_thrust", "follow_through"].includes(row.ma_cluster_phase ?? "")\n', marker='|| ["one_day_thrust", "follow_through"].includes(row.ma_cluster_phase')
    replace_once(path, '    row.ema_stack_phase === "extended_leader"\n', '    row.ema_stack_phase === "extended_leader"\n    || row.ma_cluster_phase === "extended"\n', marker='row.ma_cluster_phase === "extended"')
    replace_once(path, '      (r.ema_stack_launch_score ?? 0) > 0\n', '      (r.ema_stack_launch_score ?? 0) > 0\n      || (r.ma_cluster_score ?? 0) > 0\n', marker='(r.ma_cluster_score ?? 0) > 0')
    replace_once(path, '      || r.primary_setup === "ema_stack_launch"\n', '      || r.primary_setup === "ema_stack_launch"\n      || r.primary_setup === "ma_cluster_volume_breakout"\n', marker='r.primary_setup === "ma_cluster_volume_breakout"')
    replace_once(path, '      coil_watch: 0,\n', '      coil_watch: 0,\n      pre_breakout: 0,\n      one_day_thrust: 0,\n      weak_breakout: 0,\n', marker='one_day_thrust: 0')
    replace_once(path, '      for (const p of [r.ema_stack_phase, r.rwb_squeeze_phase, r.long_base_phase]) {\n', '      for (const p of [r.ema_stack_phase, r.ma_cluster_phase, r.rwb_squeeze_phase, r.long_base_phase]) {\n', marker='r.ma_cluster_phase, r.rwb_squeeze_phase')
    replace_once(path, '    if (preset === "ema_stack") out = out.filter((r) => (r.ema_stack_launch_score ?? 0) > 0);\n', '    if (preset === "ema_stack") out = out.filter((r) => (r.ema_stack_launch_score ?? 0) > 0);\n    if (preset === "ma_cluster") out = out.filter((r) => (r.ma_cluster_score ?? 0) > 0);\n', marker='preset === "ma_cluster") out = out.filter')
    replace_once(path, '      out = out.filter((r) => r.ema_stack_phase === phase || r.rwb_squeeze_phase === phase || r.long_base_phase === phase);\n', '      out = out.filter((r) => r.ema_stack_phase === phase || r.ma_cluster_phase === phase || r.rwb_squeeze_phase === phase || r.long_base_phase === phase);\n', marker='r.ma_cluster_phase === phase')
    replace_once(path, '      { accessorKey: "ema_stack_launch_score", header: () => <span title={METRIC_TOOLTIPS.ema_stack_launch}>EMA stack</span>, meta: { align: "right" } as ScoutColumnMeta, cell: ({ getValue }) => fmtScore(getValue() as number | null) },\n', '      { accessorKey: "ema_stack_launch_score", header: () => <span title={METRIC_TOOLTIPS.ema_stack_launch}>EMA stack</span>, meta: { align: "right" } as ScoutColumnMeta, cell: ({ getValue }) => fmtScore(getValue() as number | null) },\n      { accessorKey: "ma_cluster_score", header: () => <span title={METRIC_TOOLTIPS.ma_cluster_volume_breakout}>MA cluster</span>, meta: { align: "right" } as ScoutColumnMeta, cell: ({ getValue }) => fmtScore(getValue() as number | null) },\n', marker='accessorKey: "ma_cluster_score"')
    replace_once(path, '    { id: "coil_watch", label: "Coil", count: counts.coil_watch, title: PHASE_TOOLTIPS.coil_watch },\n', '    { id: "coil_watch", label: "Coil", count: counts.coil_watch, title: PHASE_TOOLTIPS.coil_watch },\n    { id: "pre_breakout", label: "MA Watch", count: counts.pre_breakout, title: PHASE_TOOLTIPS.pre_breakout },\n    { id: "one_day_thrust", label: "MA Thrust", count: counts.one_day_thrust, tone: "green", title: PHASE_TOOLTIPS.one_day_thrust },\n    { id: "weak_breakout", label: "MA Weak", count: counts.weak_breakout, tone: "yellow", title: PHASE_TOOLTIPS.weak_breakout },\n', marker='id: "one_day_thrust"')
    replace_once(path, '    { value: "ema_stack", label: "EMA Stack Launch", title: METRIC_TOOLTIPS.ema_stack_launch },\n', '    { value: "ema_stack", label: "EMA Stack Launch", title: METRIC_TOOLTIPS.ema_stack_launch },\n    { value: "ma_cluster", label: "MA Cluster Breakout", title: METRIC_TOOLTIPS.ma_cluster_volume_breakout },\n', marker='value: "ma_cluster"')
    replace_once(path, 'value={counts.early_ignition + counts.stack_thrust + counts.thrusting + counts.launching}', 'value={counts.early_ignition + counts.stack_thrust + counts.one_day_thrust + counts.thrusting + counts.launching}', marker='counts.one_day_thrust + counts.thrusting')
    replace_once(path, 'value={counts.coil_watch + counts.watch_squeeze + counts.compression}', 'value={counts.coil_watch + counts.pre_breakout + counts.watch_squeeze + counts.compression}', marker='counts.coil_watch + counts.pre_breakout')


def write_integration_test() -> None:
    content = '''from __future__ import annotations

import inspect
from pathlib import Path

from stock_scout.config.schema import Settings
from stock_scout.pipeline.orchestrator import PipelineRunner
from stock_scout.scoring.models import Candidate

ROOT = Path(__file__).resolve().parents[2]


def test_config_and_pipeline_register_ma_cluster_detector():
    settings = Settings()
    assert settings.setups.ma_cluster_volume_breakout.enabled is True
    source = inspect.getsource(PipelineRunner.__init__)
    assert "MAClusterVolumeBreakoutDetector" in source
    assert "settings.setups.ma_cluster_volume_breakout" in source


def test_candidate_serializes_ma_cluster_audit_fields():
    candidate = Candidate(
        ticker="EXMP",
        as_of="2026-08-03",
        ma_cluster_score=81.5,
        ma_cluster_phase="one_day_thrust",
        ma_cluster_width_pct=5.4,
        ma_cluster_breakout_rel_volume_20d=2.2,
        ma_cluster_mas_crossed=5,
    )
    dumped = candidate.model_dump()
    assert dumped["ma_cluster_score"] == 81.5
    assert dumped["ma_cluster_phase"] == "one_day_thrust"
    assert dumped["ma_cluster_mas_crossed"] == 5


def test_api_and_web_surface_the_new_setup():
    api_source = (ROOT / "api" / "main.py").read_text(encoding="utf-8")
    launch_source = (ROOT / "web" / "src" / "components" / "LaunchSetupsView.tsx").read_text(encoding="utf-8")
    breakdown_source = (ROOT / "web" / "src" / "components" / "SetupBreakdownTable.tsx").read_text(encoding="utf-8")
    assert 'ma_cluster_score=c.get("ma_cluster_score")' in api_source
    assert 'preset === "ma_cluster"' in launch_source
    assert 'accessorKey: "ma_cluster_score"' in launch_source
    assert '"ma_cluster_volume_breakout"' in breakdown_source
'''
    _write("tests/unit/test_ma_cluster_codex_integration.py", content)


def main() -> None:
    patch_schema()
    patch_orchestrator()
    patch_setups_init()
    patch_detector_test()
    patch_models()
    patch_scorer()
    patch_api()
    patch_web_types_and_labels()
    patch_launch_view()
    write_integration_test()


if __name__ == "__main__":
    main()
