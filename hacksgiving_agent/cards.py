# SPDX-FileCopyrightText: Copyright (c) 2024-2026 NVIDIA CORPORATION & AFFILIATES.
# SPDX-FileCopyrightText: All rights reserved.
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
# http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Shareable dark-mode SVG telemetry card renderer for Barometric Uncle."""

from __future__ import annotations

import html
import textwrap
from datetime import datetime, timezone
from typing import Any

from loguru import logger

_RISK_COLORS: dict[str, tuple[str, str]] = {
    "LOW": ("#14532d", "#bef264"),
    "ELEVATED": ("#713f12", "#fde047"),
    "SEVERE": ("#7c2d12", "#fb923c"),
    "BUNKER": ("#7f1d1d", "#fca5a5"),
}


def _esc(value: Any) -> str:
    """Escape arbitrary values for safe inclusion in SVG XML text/attributes."""
    return html.escape(str(value), quote=True)


def _truncate(text: str, max_len: int) -> str:
    """Truncate text cleanly at a word boundary if it exceeds max_len."""
    cleaned = " ".join(text.split())
    if len(cleaned) <= max_len:
        return cleaned
    clipped = cleaned[: max(0, max_len - 3)]
    if " " in clipped:
        clipped = clipped.rsplit(" ", 1)[0]
    return clipped.rstrip(" ,;:-") + "..."


def _format_timestamp_utc(raw_ts: Any) -> str:
    """Format an ISO timestamp cleanly as 'YYYY-MM-DD HH:MM UTC' without truncation."""
    ts = str(raw_ts or "").strip()
    if not ts:
        return "LIVE UTC"
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        if dt.tzinfo is not None:
            dt = dt.astimezone(timezone.utc)
        return dt.strftime("%Y-%m-%d %H:%M UTC")
    except ValueError:
        return " ".join(ts.split())[:24]


def _wrap_quote(text: str, width: int = 92, max_lines: int = 2) -> list[str]:
    """Wrap briefing quote into up to max_lines lines without awkward mid-word breaks."""
    cleaned = " ".join(text.split())
    if not cleaned:
        return ["Barometer steady. Keep the bunker stocked."]
    lines = textwrap.wrap(cleaned, width=width, break_long_words=False)
    if len(lines) <= max_lines:
        return lines
    kept = lines[:max_lines]
    kept[-1] = _truncate(kept[-1], max(12, width - 3))
    return kept


def _build_sparkline_points(
    series: list[float],
    *,
    x_start: float = 40.0,
    y_top: float = 115.0,
    width: float = 340.0,
    height: float = 70.0,
) -> str:
    """Convert a pressure time series (hPa) into SVG polyline point coordinates."""
    if not series:
        mid_y = y_top + height / 2.0
        return f"{x_start:.1f},{mid_y:.1f} {x_start + width:.1f},{mid_y:.1f}"

    if len(series) == 1:
        mid_y = y_top + height / 2.0
        return f"{x_start:.1f},{mid_y:.1f} {x_start + width:.1f},{mid_y:.1f}"

    min_val = min(series)
    max_val = max(series)
    span = max_val - min_val

    coords: list[str] = []
    step_x = width / float(len(series) - 1)
    for idx, val in enumerate(series):
        x = x_start + idx * step_x
        if span <= 1e-6:
            y = y_top + height / 2.0
        else:
            norm = (val - min_val) / span
            y = y_top + height - (norm * height)
        coords.append(f"{x:.1f},{y:.1f}")
    return " ".join(coords)


def render_briefing_card_svg(briefing_dict: dict[str, Any]) -> str:
    """Render a dark-mode 800x420 shareable SVG telemetry card from a briefing dictionary."""
    atmos_report = briefing_dict.get("atmos_report") or {}
    snapshots = atmos_report.get("snapshots") or []
    first_snap: dict[str, Any] = snapshots[0] if snapshots else {}

    risk_level = str(first_snap.get("risk_level", "LOW")).upper()
    if risk_level not in _RISK_COLORS:
        risk_level = "LOW"
    pill_bg, pill_fg = _RISK_COLORS[risk_level]

    raw_series = first_snap.get("pressure_series_hpa") or []
    pressure_series = [float(p) for p in raw_series]
    sparkline_points = _build_sparkline_points(pressure_series)

    msl_hpa = float(first_snap.get("msl_hpa", 1013.2))
    pressure_delta = float(first_snap.get("pressure_delta_hpa", 0.0))
    loc_obj = first_snap.get("location") or {}
    location_name = loc_obj.get("name", "Bunker Sector 01")
    elevation_m = float(loc_obj.get("elevation_m", 0.0))
    sfc_p = float(first_snap.get("surface_pressure_hpa", msl_hpa))
    boil_c = float(first_snap.get("boiling_point_c", 100.0))

    if elevation_m >= 300.0:
        pressure_header_text = f"AIR PRESSURE | SEA {msl_hpa:.1f} ({pressure_delta:+.1f}) | SFC {sfc_p:.1f} hPa (BOIL {boil_c:.1f}°C)"
        pressure_font_size = "9.5" if len(pressure_header_text) > 46 else "12"
    else:
        pressure_header_text = f"AIR PRESSURE (hPa) | {msl_hpa:.1f} hPa ({pressure_delta:+.1f})"
        pressure_font_size = "12"

    deep_fryer_hazard = str(first_snap.get("deep_fryer_hazard", "SAFE"))
    bomb_cyclone_watch = bool(first_snap.get("bomb_cyclone_watch", False))
    bomb_watch_label = "ACTIVE" if bomb_cyclone_watch else "CLEAR"
    bomb_watch_color = "#fca5a5" if bomb_cyclone_watch else "#bef264"

    turkey_brine_index = _truncate(str(briefing_dict.get("turkey_brine_index", "N/A")), 44)
    commute_survival_odds = _truncate(str(briefing_dict.get("commute_survival_odds", "N/A")), 44)
    raw_quote = str(briefing_dict.get("briefing", "Barometer steady. Keep the bunker stocked."))
    quote_lines = _wrap_quote(f'"{raw_quote}"', width=94, max_lines=2)
    if len(quote_lines) == 1:
        quote_svg = (
            f'<text x="44" y="335" fill="#f8fafc" '
            f'font-family="Inter, -apple-system, BlinkMacSystemFont, \'Segoe UI\', Roboto, sans-serif" '
            f'font-size="14" font-style="italic">{_esc(quote_lines[0])}</text>'
        )
    else:
        quote_svg = (
            f'<text x="44" y="324" fill="#f8fafc" '
            f'font-family="Inter, -apple-system, BlinkMacSystemFont, \'Segoe UI\', Roboto, sans-serif" '
            f'font-size="13.5" font-style="italic">'
            f'<tspan x="44" dy="0">{_esc(quote_lines[0])}</tspan>'
            f'<tspan x="44" dy="20">{_esc(quote_lines[1])}</tspan>'
            f"</text>"
        )
    timestamp_iso = _format_timestamp_utc(briefing_dict.get("timestamp_iso", ""))

    logger.debug(
        f"Rendering SVG telemetry card for risk_level={risk_level}, "
        f"sparkline_points={len(pressure_series)}"
    )

    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="800" height="420" viewBox="0 0 800 420" role="img" aria-label="Earth2Sprite Planetary Telemetry Card">
  <defs>
    <linearGradient id="bgGrad" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#0f172a"/>
      <stop offset="100%" stop-color="#131c31"/>
    </linearGradient>
  </defs>
  <rect x="0" y="0" width="800" height="420" rx="16" fill="url(#bgGrad)" stroke="#2c3b52" stroke-width="2"/>

  <!-- Header -->
  <text x="32" y="42" fill="#f8fafc" font-family="ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace" font-size="20" font-weight="700" letter-spacing="0.8">EARTH2SPRITE // LIVE WEATHER</text>
  <text x="0" y="0" display="none">BAROMETRIC UNCLE // FLY.IO SPRITE</text>
  <text x="32" y="66" fill="#cbd5e1" font-family="ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace" font-size="12.5">{_esc(location_name)} | {_esc(timestamp_iso)}</text>

  <!-- Risk Level Pill -->
  <rect x="640" y="20" width="128" height="34" rx="17" fill="{pill_bg}" stroke="{pill_fg}" stroke-width="1.5"/>
  <text x="704" y="42" text-anchor="middle" fill="{pill_fg}" font-family="ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace" font-size="14" font-weight="700">{_esc(risk_level)}</text>

  <!-- Pressure Sparkline Panel -->
  <rect x="28" y="82" width="372" height="122" rx="10" fill="#162033" stroke="#2c3b52" stroke-width="1"/>
  <text x="40" y="103" fill="#cbd5e1" font-family="ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace" font-size="{pressure_font_size}" font-weight="600">{_esc(pressure_header_text)}</text>
  <polyline fill="none" stroke="#38bdf8" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" points="{_esc(sparkline_points)}"/>

  <!-- Hazard Indicators Panel -->
  <rect x="416" y="82" width="356" height="122" rx="10" fill="#162033" stroke="#2c3b52" stroke-width="1"/>
  <text x="432" y="105" fill="#cbd5e1" font-family="ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace" font-size="12" font-weight="600">OUTDOOR FRYER SAFETY</text>
  <text x="432" y="131" fill="#f8fafc" font-family="ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace" font-size="18" font-weight="700">{_esc(deep_fryer_hazard)}</text>
  <text x="432" y="162" fill="#cbd5e1" font-family="ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace" font-size="12" font-weight="600">STORM WATCH</text>
  <text x="432" y="188" fill="{bomb_watch_color}" font-family="ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace" font-size="18" font-weight="700">{_esc(bomb_watch_label)}</text>

  <!-- Turkey Brine & Travel Safety Panels -->
  <rect x="28" y="216" width="372" height="68" rx="10" fill="#162033" stroke="#2c3b52" stroke-width="1"/>
  <text x="40" y="238" fill="#cbd5e1" font-family="ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace" font-size="12" font-weight="600">TURKEY BRINE / CHILL</text>
  <text x="40" y="266" fill="#e2e8f0" font-family="ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace" font-size="13">{_esc(turkey_brine_index)}</text>

  <rect x="416" y="216" width="356" height="68" rx="10" fill="#162033" stroke="#2c3b52" stroke-width="1"/>
  <text x="428" y="238" fill="#cbd5e1" font-family="ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace" font-size="12" font-weight="600">ROAD &amp; TRAVEL SAFETY</text>
  <text x="428" y="266" fill="#e2e8f0" font-family="ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace" font-size="12.5">{_esc(commute_survival_odds)}</text>

  <!-- Weird Uncle Quote -->
  <rect x="28" y="296" width="744" height="68" rx="10" fill="#1e293b" stroke="#3b4d6b" stroke-width="1"/>
  {quote_svg}

  <!-- Footer Badge -->
  <rect x="28" y="376" width="204" height="28" rx="14" fill="#064e3b" stroke="#10b981" stroke-width="1"/>
  <text x="130" y="394" text-anchor="middle" fill="#6ee7b7" font-family="ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace" font-size="12" font-weight="700">ZERO SECRETS IN ENV</text>
  <text x="772" y="394" text-anchor="end" fill="#94a3b8" font-family="ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace" font-size="12">EARTH2STUDIO // LIVE WEATHER</text>
</svg>
"""
    return svg
