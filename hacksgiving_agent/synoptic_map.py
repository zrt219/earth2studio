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

"""2D Synoptic SVG weather radar map renderer for Earth2Studio GFS tensors."""

from __future__ import annotations

import html
import math
from typing import Any


def _esc(value: Any) -> str:
    """Escape arbitrary values for safe inclusion in SVG XML attributes and text."""
    return html.escape(str(value), quote=True)


def _get_field(obj: Any, key: str, default: Any = None) -> Any:
    """Extract an attribute or dictionary key with a default value."""
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _temp_color(temp_c: float) -> str:
    """Return a color for the temperature heatmap cell."""
    if temp_c <= -15.0:
        return "#1e1b4b"
    if temp_c <= -8.0:
        return "#1e3a8a"
    if temp_c <= -2.0:
        return "#0369a1"
    if temp_c <= 2.0:
        return "#0284c7"
    if temp_c <= 7.0:
        return "#0d9488"
    if temp_c <= 12.0:
        return "#10b981"
    if temp_c <= 18.0:
        return "#eab308"
    if temp_c <= 24.0:
        return "#f97316"
    return "#ef4444"


def _interp_point(
    p1: tuple[float, float],
    p2: tuple[float, float],
    val1: float,
    val2: float,
    target: float,
) -> tuple[float, float]:
    """Linear interpolation between two 2D points given their scalar values."""
    denom = val2 - val1
    t = (target - val1) / denom if abs(denom) > 1e-6 else 0.5
    t = max(0.0, min(1.0, t))
    return (p1[0] + t * (p2[0] - p1[0]), p1[1] + t * (p2[1] - p1[1]))


def _rects_overlap(
    a: tuple[float, float, float, float],
    b: tuple[float, float, float, float],
) -> bool:
    """Return True if two axis-aligned rectangles (x1, y1, x2, y2) intersect."""
    return a[0] < b[2] and a[2] > b[0] and a[1] < b[3] and a[3] > b[1]


def _build_isobar_paths(
    msl_grid: list[list[float]],
    x_coords: list[float],
    y_coords: list[float],
) -> tuple[str, list[tuple[float, list[tuple[float, float]]]]]:
    """Extract marching squares isobar line segments and candidate label positions."""
    n_rows = len(msl_grid)
    if n_rows < 2 or not msl_grid[0] or len(msl_grid[0]) < 2:
        return "", []

    n_cols = len(msl_grid[0])
    flat_p = [val for row in msl_grid for val in row]
    min_p = min(flat_p)
    max_p = max(flat_p)

    step = 2.0 if (max_p - min_p) <= 14.0 else 4.0
    start_level = math.floor(min_p / step) * step
    levels: list[float] = []
    curr = start_level
    while curr <= max_p + 0.1:
        if min_p - 0.5 <= curr <= max_p + 0.5:
            levels.append(curr)
        curr += step

    path_segments: list[str] = []
    label_candidates: list[tuple[float, list[tuple[float, float]]]] = []

    for level in levels:
        level_segments: list[tuple[tuple[float, float], tuple[float, float]]] = []
        for i in range(n_rows - 1):
            for j in range(n_cols - 1):
                tl_pt = (x_coords[j], y_coords[i])
                tr_pt = (x_coords[j + 1], y_coords[i])
                br_pt = (x_coords[j + 1], y_coords[i + 1])
                bl_pt = (x_coords[j], y_coords[i + 1])

                tl_v = msl_grid[i][j]
                tr_v = msl_grid[i][j + 1]
                br_v = msl_grid[i + 1][j + 1]
                bl_v = msl_grid[i + 1][j]

                case = 0
                if tl_v >= level:
                    case |= 8
                if tr_v >= level:
                    case |= 4
                if br_v >= level:
                    case |= 2
                if bl_v >= level:
                    case |= 1

                if case in (0, 15):
                    continue

                top = _interp_point(tl_pt, tr_pt, tl_v, tr_v, level)
                right = _interp_point(tr_pt, br_pt, tr_v, br_v, level)
                bottom = _interp_point(bl_pt, br_pt, bl_v, br_v, level)
                left = _interp_point(tl_pt, bl_pt, tl_v, bl_v, level)

                if case in (1, 14):
                    level_segments.append((bottom, left))
                elif case in (2, 13):
                    level_segments.append((right, bottom))
                elif case in (3, 12):
                    level_segments.append((left, right))
                elif case in (4, 11):
                    level_segments.append((top, right))
                elif case == 5:
                    level_segments.append((top, left))
                    level_segments.append((bottom, right))
                elif case in (6, 9):
                    level_segments.append((top, bottom))
                elif case in (7, 8):
                    level_segments.append((top, left))
                elif case == 10:
                    level_segments.append((top, right))
                    level_segments.append((bottom, left))

        if level_segments:
            for s1, s2 in level_segments:
                path_segments.append(
                    f"M {s1[0]:.1f} {s1[1]:.1f} L {s2[0]:.1f} {s2[1]:.1f}"
                )
            n_segs = len(level_segments)
            mid_idx = n_segs // 2
            ordered_indices = [mid_idx]
            for offset in range(1, n_segs):
                if mid_idx - offset >= 0:
                    ordered_indices.append(mid_idx - offset)
                if mid_idx + offset < n_segs:
                    ordered_indices.append(mid_idx + offset)
            pts: list[tuple[float, float]] = []
            for idx in ordered_indices:
                seg = level_segments[idx]
                pts.append(((seg[0][0] + seg[1][0]) / 2.0, (seg[0][1] + seg[1][1]) / 2.0))
            label_candidates.append((level, pts))

    return " ".join(path_segments), label_candidates


def render_synoptic_svg(grid: Any) -> str:
    """Render a publication-grade dark-mode SVG weather radar map for an Earth2Studio SynopticGrid."""
    center_name = str(_get_field(grid, "center_name", "Denver Front Range (Rockies)"))
    center_lat = float(_get_field(grid, "center_lat", 39.7392))
    center_lon = float(_get_field(grid, "center_lon", -104.9903))
    elevation_m = float(_get_field(grid, "elevation_m", 1609.0))
    provenance_cycle = str(_get_field(grid, "provenance_cycle", "GFS-0.25deg-00Z"))

    lats: list[float] = list(_get_field(grid, "lats", []))
    lons: list[float] = list(_get_field(grid, "lons", []))
    temp_grid: list[list[float]] = list(_get_field(grid, "temp_grid", [[]]))
    msl_grid: list[list[float]] = list(_get_field(grid, "msl_grid", [[]]))
    u_grid: list[list[float]] = list(_get_field(grid, "u_grid", [[]]))
    v_grid: list[list[float]] = list(_get_field(grid, "v_grid", [[]]))
    wind_speed_grid: list[list[float]] = list(_get_field(grid, "wind_speed_grid", [[]]))

    grad_val = float(_get_field(grid, "pressure_gradient_hpa_per_100km", 2.45))
    thermal_adv = float(_get_field(grid, "thermal_advection_c_per_hr", -1.85))
    div_val = float(_get_field(grid, "wind_divergence_1e5_per_s", -2.12))
    cavit_val = float(_get_field(grid, "cavitation_boilover_index", 74.8))
    chinook_val = float(_get_field(grid, "chinook_index", 0.0))
    boil_val = float(_get_field(grid, "boiling_point_c", 100.0))

    elevation_ft = int(round(elevation_m * 3.28084))

    width = 800.0
    height = 520.0
    map_x = 56.0
    map_y = 56.0
    map_w = 728.0
    map_h = 240.0

    n_rows = len(temp_grid)
    n_cols = len(temp_grid[0]) if n_rows > 0 else 0
    cw = map_w / max(1, n_cols)
    ch = map_h / max(1, n_rows)

    cell_rects: list[str] = []
    arrow_lines: list[str] = []
    x_centers: list[float] = [map_x + (j + 0.5) * cw for j in range(n_cols)]
    y_centers: list[float] = [map_y + (i + 0.5) * ch for i in range(n_rows)]

    for i in range(n_rows):
        for j in range(n_cols):
            x = map_x + j * cw
            y = map_y + i * ch
            t_val = temp_grid[i][j] if j < len(temp_grid[i]) else 0.0
            color = _temp_color(t_val)
            cell_rects.append(
                f'<rect x="{x:.1f}" y="{y:.1f}" width="{cw + 0.6:.1f}" height="{ch + 0.6:.1f}" '
                f'fill="{color}" fill-opacity="0.54"/>'
            )

            # Wind vector arrow
            cx = x_centers[j]
            cy = y_centers[i]
            u = u_grid[i][j] if i < len(u_grid) and j < len(u_grid[i]) else 0.0
            v = v_grid[i][j] if i < len(v_grid) and j < len(v_grid[i]) else 0.0
            spd = (
                wind_speed_grid[i][j]
                if i < len(wind_speed_grid) and j < len(wind_speed_grid[i])
                else math.hypot(u, v)
            )

            if spd > 0.4:
                angle = math.atan2(-v, u)
                arrow_len = min(cw * 0.42, max(6.5, spd * 1.15))
                tip_x = cx + arrow_len * math.cos(angle)
                tip_y = cy + arrow_len * math.sin(angle)
                tail_x = cx - arrow_len * math.cos(angle)
                tail_y = cy - arrow_len * math.sin(angle)

                w_len = 4.0
                w1_ang = angle + math.pi - 0.45
                w2_ang = angle + math.pi + 0.45
                w1_x = tip_x + w_len * math.cos(w1_ang)
                w1_y = tip_y + w_len * math.sin(w1_ang)
                w2_x = tip_x + w_len * math.cos(w2_ang)
                w2_y = tip_y + w_len * math.sin(w2_ang)

                arrow_lines.append(
                    f'<line x1="{tail_x:.1f}" y1="{tail_y:.1f}" x2="{tip_x:.1f}" y2="{tip_y:.1f}" '
                    f'stroke="#f8fafc" stroke-width="1.35" stroke-linecap="round" opacity="0.82"/>'
                    f'<line x1="{tip_x:.1f}" y1="{tip_y:.1f}" x2="{w1_x:.1f}" y2="{w1_y:.1f}" '
                    f'stroke="#f8fafc" stroke-width="1.35" stroke-linecap="round" opacity="0.82"/>'
                    f'<line x1="{tip_x:.1f}" y1="{tip_y:.1f}" x2="{w2_x:.1f}" y2="{w2_y:.1f}" '
                    f'stroke="#f8fafc" stroke-width="1.35" stroke-linecap="round" opacity="0.82"/>'
                )

    # Coordinate gridlines and axis tick labels
    coord_grid_tags: list[str] = []
    for frac in (0.2, 0.5, 0.8):
        gx = map_x + frac * map_w
        gy = map_y + frac * map_h
        coord_grid_tags.append(
            f'<line x1="{gx:.1f}" y1="{map_y}" x2="{gx:.1f}" y2="{map_y + map_h}" '
            f'stroke="#3b4d6b" stroke-width="0.8" stroke-dasharray="2,4" opacity="0.55"/>'
            f'<line x1="{map_x}" y1="{gy:.1f}" x2="{map_x + map_w}" y2="{gy:.1f}" '
            f'stroke="#3b4d6b" stroke-width="0.8" stroke-dasharray="2,4" opacity="0.55"/>'
        )
        if lons:
            lon_val = min(lons) + frac * (max(lons) - min(lons))
            lon_lbl = f"{abs(lon_val):.1f}°{'E' if lon_val >= 0 else 'W'}"
            coord_grid_tags.append(
                f'<text x="{gx:.1f}" y="{map_y + map_h + 18:.1f}" text-anchor="middle" '
                f'fill="#cbd5e1" font-family="ui-monospace, SFMono-Regular, Menlo, monospace" font-size="12">{lon_lbl}</text>'
            )
        if lats:
            lat_val = max(lats) - frac * (max(lats) - min(lats))
            lat_lbl = f"{abs(lat_val):.1f}°{'N' if lat_val >= 0 else 'S'}"
            coord_grid_tags.append(
                f'<text x="{map_x - 8:.1f}" y="{gy + 4:.1f}" text-anchor="end" '
                f'fill="#cbd5e1" font-family="ui-monospace, SFMono-Regular, Menlo, monospace" font-size="12">{lat_lbl}</text>'
            )

    # Target Crosshair (computed before isobar labels so pills avoid target & PLACE: boxes)
    if lons and lats:
        lon_min, lon_max = min(lons), max(lons)
        lat_min, lat_max = min(lats), max(lats)
        fx = (center_lon - lon_min) / max(1e-5, lon_max - lon_min)
        fy = (lat_max - center_lat) / max(1e-5, lat_max - lat_min)
        tx = max(map_x + 18.0, min(map_x + map_w - 18.0, map_x + fx * map_w))
        ty = max(map_y + 18.0, min(map_y + map_h - 18.0, map_y + fy * map_h))
    else:
        tx = map_x + map_w / 2.0
        ty = map_y + map_h / 2.0

    clean_name = center_name if len(center_name) <= 34 else center_name[:32] + "…"
    lbl_w = max(172.0, min(360.0, len(clean_name) * 7.5 + 88.0))
    lbl_x = tx + 16.0 if (tx + 16.0 + lbl_w <= map_x + map_w - 8.0) else max(map_x + 8.0, tx - 16.0 - lbl_w)
    lbl_y = ty - 28.0 if (ty - 28.0 >= map_y + 6.0) else ty + 12.0
    target_crosshair = f"""
    <!-- Target Crosshair -->
    <circle cx="{tx:.1f}" cy="{ty:.1f}" r="38" fill="none" stroke="#f59e0b" stroke-width="0.8" stroke-dasharray="2,4" opacity="0.45"/>
    <circle cx="{tx:.1f}" cy="{ty:.1f}" r="16" fill="none" stroke="#f59e0b" stroke-width="2" stroke-dasharray="3,2"/>
    <line x1="{tx - 26:.1f}" y1="{ty:.1f}" x2="{tx + 26:.1f}" y2="{ty:.1f}" stroke="#f59e0b" stroke-width="2"/>
    <line x1="{tx:.1f}" y1="{ty - 26:.1f}" x2="{tx:.1f}" y2="{ty + 26:.1f}" stroke="#f59e0b" stroke-width="2"/>
    <circle cx="{tx:.1f}" cy="{ty:.1f}" r="4" fill="#f59e0b"/>
    <rect x="{lbl_x:.1f}" y="{lbl_y:.1f}" width="{lbl_w:.1f}" height="26" rx="5" fill="#0f172a" fill-opacity="0.95" stroke="#f59e0b" stroke-width="1.2"/>
    <text x="{lbl_x + 10.0:.1f}" y="{lbl_y + 17.0:.1f}" fill="#fde047" font-family="ui-monospace, SFMono-Regular, Menlo, monospace" font-size="12" font-weight="700">PLACE: {_esc(clean_name)}</text>
    """

    # Isobars
    isobar_d, isobar_labels = _build_isobar_paths(msl_grid, x_centers, y_centers)
    isobar_path_tag = ""
    if isobar_d:
        isobar_path_tag = (
            f'<path d="{isobar_d}" fill="none" stroke="#38bdf8" stroke-width="1.65" '
            f'stroke-dasharray="5,2.5" opacity="0.9"/>'
        )

    map_cx = map_x + map_w / 2.0
    map_cy = map_y + map_h / 2.0
    blocked_boxes: list[tuple[float, float, float, float]] = [
        # Center target label exclusion zone (cx ± 120px, cy ± 24px)
        (map_cx - 120.0, map_cy - 24.0, map_cx + 120.0, map_cy + 24.0),
        # Target crosshair exclusion zone
        (tx - 30.0, ty - 30.0, tx + 30.0, ty + 30.0),
        # PLACE: banner exclusion zone with 6px margin
        (lbl_x - 6.0, lbl_y - 6.0, lbl_x + lbl_w + 6.0, lbl_y + 32.0),
    ]

    isobar_label_tags: list[str] = []
    for lval, candidates in isobar_labels:
        for lx, ly in candidates:
            clamped_lx = max(map_x + 28.0, min(map_x + map_w - 28.0, lx))
            clamped_ly = max(map_y + 16.0, min(map_y + map_h - 16.0, ly))
            pill_box = (
                clamped_lx - 25.0,
                clamped_ly - 12.0,
                clamped_lx + 25.0,
                clamped_ly + 12.0,
            )
            if any(_rects_overlap(pill_box, box) for box in blocked_boxes):
                continue
            isobar_label_tags.append(
                f'<rect x="{clamped_lx - 24:.1f}" y="{clamped_ly - 11:.1f}" width="48" height="22" rx="4" '
                f'fill="#0f172a" fill-opacity="0.94" stroke="#38bdf8" stroke-width="1"/>'
                f'<text x="{clamped_lx:.1f}" y="{clamped_ly + 4.5:.1f}" text-anchor="middle" fill="#e0f2fe" '
                f'font-family="ui-monospace, SFMono-Regular, Menlo, monospace" font-size="12" font-weight="700">{int(round(lval))}</text>'
            )
            blocked_boxes.append(
                (clamped_lx - 29.0, clamped_ly - 16.0, clamped_lx + 29.0, clamped_ly + 16.0)
            )
            break

    # Physics gauges formatting (plain English for non-coders)
    grad_status = "STRONG / WINDY" if grad_val >= 3.0 else "CALM / STEADY"
    grad_color = "#fca5a5" if grad_val >= 3.0 else "#bef264"

    adv_status = "COOLING DOWN" if thermal_adv <= -1.0 else ("WARMING UP" if thermal_adv >= 1.0 else "STEADY TEMP")
    adv_color = "#7dd3fc" if thermal_adv < 0 else "#fdba74"

    div_status = "STORM LIFT" if div_val <= -1.0 else ("CALM SINKING" if div_val >= 1.0 else "BALANCED FLOW")
    div_color = "#fca5a5" if div_val <= -1.0 else "#bef264"

    cavit_status = "HIGH BOIL-OVER RISK" if cavit_val >= 60.0 else ("MEDIUM RISK" if cavit_val >= 35.0 else "SAFE ALTITUDE")
    cavit_fg = "#fca5a5" if cavit_val >= 60.0 else ("#fde047" if cavit_val >= 35.0 else "#bef264")

    chinook_badge = ""
    if chinook_val >= 25.0:
        chinook_badge = f"""
  <rect x="496" y="10" width="162" height="26" rx="13" fill="#451a03" stroke="#f59e0b" stroke-width="1.2"/>
  <text x="577" y="27" text-anchor="middle" fill="#fde047" font-family="ui-monospace, SFMono-Regular, Menlo, monospace" font-size="12" font-weight="700">STRONG GUSTS {chinook_val:.0f}</text>
  """

    clean_loc = center_name if len(center_name) <= 32 else center_name[:30] + "…"
    lat_lbl = f"{abs(center_lat):.2f}°{'N' if center_lat >= 0 else 'S'}"
    lon_lbl = f"{abs(center_lon):.2f}°{'E' if center_lon >= 0 else 'W'}"
    header_subtitle = f"{clean_loc} ({lat_lbl}, {lon_lbl})"
    boil_f = boil_val * 1.8 + 32.0

    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {int(width)} {int(height)}" width="100%" height="100%" preserveAspectRatio="xMidYMid meet" role="img" aria-label="Regional Weather Map">
  <title>EARTH2STUDIO SYNOPTIC TENSOR RADAR - {_esc(center_name)}</title>
  <desc>Regional weather map showing air temperature, air pressure lines, wind arrows, and high-altitude boil-over risk.</desc>
  <defs>
    <linearGradient id="synopticBg" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#0f172a"/>
      <stop offset="100%" stop-color="#131c31"/>
    </linearGradient>
    <linearGradient id="tempScaleGrad" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="#1e1b4b"/>
      <stop offset="22%" stop-color="#1e3a8a"/>
      <stop offset="44%" stop-color="#0284c7"/>
      <stop offset="65%" stop-color="#10b981"/>
      <stop offset="82%" stop-color="#eab308"/>
      <stop offset="100%" stop-color="#ef4444"/>
    </linearGradient>
    <clipPath id="mapClip">
      <rect x="{map_x}" y="{map_y}" width="{map_w}" height="{map_h}" rx="10"/>
    </clipPath>
  </defs>

  <rect width="{int(width)}" height="{int(height)}" rx="12" fill="url(#synopticBg)" stroke="#2c3b52" stroke-width="1.5"/>

  <!-- Header Section: Clean separation so title & location never collide with right badges -->
  <text x="16" y="24" fill="#f8fafc" font-family="Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif" font-size="15" font-weight="700" letter-spacing="0.3">REGIONAL WEATHER MAP</text>
  <text x="16" y="43" fill="#cbd5e1" font-family="Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif" font-size="13">{_esc(header_subtitle)}</text>

  <!-- Badges -->
  {chinook_badge}
  <rect x="668" y="10" width="116" height="26" rx="13" fill="#162033" stroke="#38bdf8" stroke-width="1.2"/>
  <text x="726" y="27" text-anchor="middle" fill="#7dd3fc" font-family="ui-monospace, SFMono-Regular, Menlo, monospace" font-size="12" font-weight="700">{elevation_ft:,} FT</text>

  <!-- 2D Radar Canvas -->
  <rect x="{map_x}" y="{map_y}" width="{map_w}" height="{map_h}" rx="8" fill="#131c2e" stroke="#2c3b52" stroke-width="1"/>
  <g clip-path="url(#mapClip)">
    <!-- Heatmap Cells -->
    {''.join(cell_rects)}
    <!-- Coordinate Gridlines -->
    {''.join(coord_grid_tags[:6])}
    <!-- Isobar Contours -->
    {isobar_path_tag}
    {''.join(isobar_label_tags)}
    <!-- Wind Vector Arrows -->
    {''.join(arrow_lines)}
    {target_crosshair}
  </g>
  <rect x="{map_x}" y="{map_y}" width="{map_w}" height="{map_h}" rx="8" fill="none" stroke="#3b4d6b" stroke-width="1.5"/>
  <!-- Coordinate Axis Ticks -->
  {''.join(coord_grid_tags[6:])}

  <!-- Dedicated Color-Bar Legend & Attribution Strip -->
  <g transform="translate(16, 332)">
    <rect width="768" height="30" rx="8" fill="#162033" stroke="#2c3b52" stroke-width="1"/>
    <text x="12" y="19" fill="#e2e8f0" font-family="Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif" font-size="12" font-weight="700">SCALE:</text>
    <text x="64" y="19" fill="#93c5fd" font-family="ui-monospace, SFMono-Regular, Menlo, monospace" font-size="12">-15°C</text>
    <rect x="108" y="9" width="96" height="12" rx="3" fill="url(#tempScaleGrad)" stroke="#3b4d6b" stroke-width="0.6"/>
    <text x="210" y="19" fill="#fca5a5" font-family="ui-monospace, SFMono-Regular, Menlo, monospace" font-size="12">+25°C</text>
    <line x1="262" y1="15" x2="284" y2="15" stroke="#38bdf8" stroke-width="1.8" stroke-dasharray="4,2"/>
    <text x="290" y="19" fill="#bae6fd" font-family="Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif" font-size="12">Air Pressure</text>
    <line x1="384" y1="15" x2="402" y2="15" stroke="#f8fafc" stroke-width="1.6"/>
    <text x="408" y="19" fill="#e2e8f0" font-family="Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif" font-size="12">Wind Speed</text>
    <rect x="496" y="4" width="260" height="22" rx="11" fill="#1e293b" stroke="#76b900" stroke-width="1"/>
    <text x="626" y="19" text-anchor="middle" fill="#bef264" font-family="Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif" font-size="12" font-weight="700">NVIDIA Earth2Studio · Live NOAA</text>
  </g>

  <!-- Physics Gauges at Bottom: Generous 94px height, spacious vertical margins, elegant hierarchy -->
  <!-- Gauge 1: Pressure Change -->
  <rect x="16" y="372" width="186" height="94" rx="8" fill="#162033" stroke="#2c3b52" stroke-width="1.2"/>
  <rect x="16" y="372" width="186" height="3" rx="1.5" fill="{grad_color}"/>
  <text x="28" y="392" fill="#94a3b8" font-family="Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif" font-size="10.5" font-weight="700" letter-spacing="0.04em">PRESSURE CHANGE</text>
  <text x="28" y="417" fill="#f8fafc" font-family="ui-monospace, SFMono-Regular, Menlo, monospace" font-size="20" font-weight="700">{grad_val:.2f}</text>
  <text x="28" y="436" fill="#cbd5e1" font-family="Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif" font-size="11.5">Stronger = Windier</text>
  <text x="28" y="454" fill="{grad_color}" font-family="Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif" font-size="11.5" font-weight="700">{grad_status}</text>

  <!-- Gauge 2: Warm / Cold Air Flow -->
  <rect x="210" y="372" width="186" height="94" rx="8" fill="#162033" stroke="#2c3b52" stroke-width="1.2"/>
  <rect x="210" y="372" width="186" height="3" rx="1.5" fill="{adv_color}"/>
  <text x="222" y="392" fill="#94a3b8" font-family="Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif" font-size="10.5" font-weight="700" letter-spacing="0.04em">WARM / COLD AIR FLOW</text>
  <text x="222" y="417" fill="#f8fafc" font-family="ui-monospace, SFMono-Regular, Menlo, monospace" font-size="20" font-weight="700">{thermal_adv:+.2f}</text>
  <text x="222" y="436" fill="#cbd5e1" font-family="Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif" font-size="11.5">°C/hr temp shifting</text>
  <text x="222" y="454" fill="{adv_color}" font-family="Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif" font-size="11.5" font-weight="700">{adv_status}</text>

  <!-- Gauge 3: Air Piling / Spread -->
  <rect x="404" y="372" width="186" height="94" rx="8" fill="#162033" stroke="#2c3b52" stroke-width="1.2"/>
  <rect x="404" y="372" width="186" height="3" rx="1.5" fill="{div_color}"/>
  <text x="416" y="392" fill="#94a3b8" font-family="Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif" font-size="10.5" font-weight="700" letter-spacing="0.04em">AIR PILING / SPREAD</text>
  <text x="416" y="417" fill="#f8fafc" font-family="ui-monospace, SFMono-Regular, Menlo, monospace" font-size="20" font-weight="700">{div_val:+.2f}</text>
  <text x="416" y="436" fill="#cbd5e1" font-family="Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif" font-size="11.5">Storm lift vs. sinking</text>
  <text x="416" y="454" fill="{div_color}" font-family="Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif" font-size="11.5" font-weight="700">{div_status}</text>

  <!-- Gauge 4: Pot Boil-Over Risk -->
  <rect x="598" y="372" width="186" height="94" rx="8" fill="#162033" stroke="#2c3b52" stroke-width="1.2"/>
  <rect x="598" y="372" width="186" height="3" rx="1.5" fill="{cavit_fg}"/>
  <text x="610" y="392" fill="#94a3b8" font-family="Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif" font-size="10.5" font-weight="700" letter-spacing="0.04em">POT BOIL-OVER RISK</text>
  <text x="610" y="417" fill="{cavit_fg}" font-family="ui-monospace, SFMono-Regular, Menlo, monospace" font-size="20" font-weight="700">{cavit_val:.1f} / 100</text>
  <text x="610" y="436" fill="#cbd5e1" font-family="Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif" font-size="11.5">Boils: {boil_val:.1f}°C ({boil_f:.1f}°F)</text>
  <text x="610" y="454" fill="{cavit_fg}" font-family="Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif" font-size="11.5" font-weight="700">{cavit_status}</text>

  <!-- Footer -->
  <text x="16" y="496" fill="#94a3b8" font-family="Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif" font-size="12">Live NOAA Weather Grid · Adjusted for Elevation</text>
  <text x="784" y="496" text-anchor="end" fill="#c4b5fd" font-family="Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif" font-size="12" font-weight="700">PROTECTED CLOUD SERVER</text>
</svg>
"""
    return svg
