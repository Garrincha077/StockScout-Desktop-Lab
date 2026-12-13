"""Render static candlestick examples embedded in a stop-oracle result."""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any

import pandas as pd
from PIL import Image, ImageDraw, ImageFont

INK = "#111827"
MUTED = "#4b5563"
GRID = "#e5e7eb"
BLUE = "#2563eb"
BLUE_LIGHT = "#60a5fa"
ORANGE = "#d97706"


def _font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    name = "seguisb.ttf" if bold else "segoeui.ttf"
    path = Path("C:/Windows/Fonts") / name
    return ImageFont.truetype(str(path), size) if path.exists() else ImageFont.load_default()


def _dashed_line(
    draw: ImageDraw.ImageDraw,
    start: tuple[float, float],
    end: tuple[float, float],
    fill: str,
    width: int = 2,
    dash: int = 8,
) -> None:
    x1, y1 = start
    x2, y2 = end
    length = math.hypot(x2 - x1, y2 - y1)
    if not length:
        return
    ux, uy = (x2 - x1) / length, (y2 - y1) / length
    distance = 0.0
    while distance < length:
        stop = min(distance + dash, length)
        draw.line(
            (x1 + ux * distance, y1 + uy * distance, x1 + ux * stop, y1 + uy * stop),
            fill=fill,
            width=width,
        )
        distance += dash * 2


def render(example: dict[str, Any], output: Path, rank: int) -> Path:
    frame = pd.DataFrame(example["chart_points"])
    frame["date"] = pd.to_datetime(frame["date"])
    width, height = 1600, 850
    left, right, top, bottom = 90, 1550, 125, 755
    image = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(image)
    prices = [
        float(value)
        for column in ("low", "high")
        for value in frame[column]
        if pd.notna(value)
    ] + [float(example["entry_fill"]), float(example["stop"])]
    low, high = min(prices), max(prices)
    padding = max((high - low) * 0.06, high * 0.005)
    low, high = low - padding, high + padding

    def px(index: int) -> float:
        return left + index * (right - left) / max(len(frame) - 1, 1)

    def py(value: float) -> float:
        return bottom - (value - low) / (high - low) * (bottom - top)

    draw.text((left, 30), f"{example['ticker']} - MA-cluster stop example", font=_font(25, True), fill=INK)
    subtitle = (
        f"Signal {example['signal_date']}  |  entry {float(example['entry_fill']):.2f}  |  "
        f"stop {float(example['stop']):.2f}  |  risk {float(example['risk_pct']):.2f}%  |  "
        f"6m {float(example['r']):.2f}R"
    )
    draw.text((left, 72), subtitle, font=_font(16), fill=MUTED)
    for tick in range(7):
        value = low + tick * (high - low) / 6
        y = py(value)
        draw.line((left, y, right, y), fill=GRID, width=1)
        draw.text((right + 8, y - 9), f"{value:.2f}", font=_font(13), fill=MUTED)
    draw.line((left, top, left, bottom), fill=INK, width=1)
    draw.line((left, bottom, right, bottom), fill=INK, width=1)
    body_width = max(2.0, min(5.0, (right - left) / len(frame) * 0.55))
    for index, row in frame.iterrows():
        point = px(index)
        rising = float(row["close"]) >= float(row["open"])
        color = BLUE if rising else ORANGE
        draw.line((point, py(float(row["low"])), point, py(float(row["high"]))), fill=color, width=1)
        y_open, y_close = py(float(row["open"])), py(float(row["close"]))
        y1, y2 = min(y_open, y_close), max(y_open, y_close)
        if y2 - y1 < 1:
            y2 = y1 + 1
        draw.rectangle(
            (point - body_width / 2, y1, point + body_width / 2, y2),
            outline=color,
            fill=("white" if rising else color),
            width=1,
        )
    for column, color, line_width in (
        ("ema10", BLUE_LIGHT, 2),
        ("ema20", BLUE, 2),
        ("sma50", INK, 3),
    ):
        points = [
            (px(index), py(float(value)))
            for index, value in enumerate(frame[column])
            if pd.notna(value)
        ]
        if len(points) > 1:
            draw.line(points, fill=color, width=line_width, joint="curve")
    signal_index = int(frame.index[frame["date"] == pd.Timestamp(example["signal_date"])][0])
    entry_index = int(frame.index[frame["date"] == pd.Timestamp(example["entry_date"])][0])
    _dashed_line(draw, (px(signal_index), top), (px(signal_index), bottom), MUTED, 2, 7)
    stop_y = py(float(example["stop"]))
    _dashed_line(draw, (left, stop_y), (right, stop_y), ORANGE, 2, 9)
    entry_x, entry_y = px(entry_index), py(float(example["entry_fill"]))
    draw.polygon(
        [(entry_x, entry_y - 10), (entry_x - 8, entry_y + 7), (entry_x + 8, entry_y + 7)],
        fill=BLUE,
        outline=INK,
    )
    previous_month: tuple[int, int] | None = None
    for index, stamp in enumerate(frame["date"]):
        month = (stamp.year, stamp.month)
        if month != previous_month and stamp.month % 2 == 1:
            x = px(index)
            draw.line((x, bottom, x, bottom + 5), fill=INK, width=1)
            draw.text((x - 25, bottom + 10), stamp.strftime("%Y-%m"), font=_font(12), fill=MUTED)
        previous_month = month
    legend_y = 803
    legend = [
        (BLUE_LIGHT, "EMA10"), (BLUE, "EMA20"), (INK, "SMA50"),
        (MUTED, "Signal"), (BLUE, "Entry"), (ORANGE, "Stop"),
    ]
    cursor = left
    for color, label in legend:
        draw.line((cursor, legend_y, cursor + 24, legend_y), fill=color, width=3)
        draw.text((cursor + 31, legend_y - 9), label, font=_font(13), fill=MUTED)
        cursor += 105
    output.mkdir(parents=True, exist_ok=True)
    path = output / f"{rank:02d}_{example['ticker']}_{example['signal_date']}.png"
    image.save(path, format="PNG", optimize=True)
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    report = json.loads(args.input.read_text(encoding="utf-8"))
    paths = [render(example, args.out, rank) for rank, example in enumerate(report["top_examples"], 1)]
    for path in paths:
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
