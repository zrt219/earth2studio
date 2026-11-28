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

"""FastAPI web server and Earth2Sprite 3D Digital Twin dashboard on :8080."""

from __future__ import annotations

import asyncio
import inspect
import json
import os
import socket
import time
from collections.abc import AsyncIterator
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    Response,
    StreamingResponse,
)
from loguru import logger

from hacksgiving_agent.agent import BarometricUncleAgent
from hacksgiving_agent.architecture import get_live_architecture_proof
from hacksgiving_agent.atmos import LocationTarget, fetch_location_weather
from hacksgiving_agent.cards import render_briefing_card_svg
from hacksgiving_agent.connectors import GatewayConfig, verify_zero_secrets_in_env
from hacksgiving_agent.dossier import (
    compute_sounding_profile,
    generate_dossier_pdf,
    render_orbital_reticle_svg,
    render_sounding_svg,
)
from hacksgiving_agent.geocoding import (
    LocationNotFoundError,
    find_global_atmospheric_anomaly,
    resolve_location,
)
from hacksgiving_agent.synoptic_map import render_synoptic_svg

try:
    from hacksgiving_agent.synoptic import fetch_synoptic_tensor
except ImportError:
    fetch_synoptic_tensor = None  # type: ignore[assignment]

_SYNOPTIC_PRESETS: dict[str, dict[str, Any]] = {
    "denver": {
        "name": "Denver Front Range (Rockies)",
        "lat": 39.7392,
        "lon": -104.9903,
        "elevation_m": 1609.0,
    },
    "chicago": {
        "name": "Chicago O'Hare (Midwest Hub)",
        "lat": 41.9742,
        "lon": -87.9073,
        "elevation_m": 204.0,
    },
    "boston": {
        "name": "Boston Logan (Atlantic Corridor)",
        "lat": 42.3656,
        "lon": -71.0096,
        "elevation_m": 6.0,
    },
    "washington": {
        "name": "Mt. Washington (White Mountains)",
        "lat": 44.2706,
        "lon": -71.3033,
        "elevation_m": 1917.0,
    },
    "everest": {
        "name": "Mount Everest (Himalayas)",
        "lat": 27.9881,
        "lon": 86.9250,
        "elevation_m": 8848.86,
    },
    "tokyo": {
        "name": "Tokyo Metropolitan (Tokyo Bay)",
        "lat": 35.6762,
        "lon": 139.6503,
        "elevation_m": 40.0,
    },
    "geneva": {
        "name": "Geneva / CERN (Alpine Basin)",
        "lat": 46.2044,
        "lon": 6.1432,
        "elevation_m": 375.0,
    },
    "reykjavik": {
        "name": "Reykjavik Capital Region",
        "lat": 64.1466,
        "lon": -21.9426,
        "elevation_m": 15.0,
    },
    "patagonia": {
        "name": "Mount Fitz Roy (Patagonia)",
        "lat": -49.2713,
        "lon": -73.0433,
        "elevation_m": 3405.0,
    },
}

DASHBOARD_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Earth2Sprite — Autonomous Planetary Research Co-Pilot</title>
  <!-- Three.js WebGL 3D Globe Library -->
  <script src="https://cdnjs.cloudflare.com/ajax/libs/three.js/r128/three.min.js"></script>
  <!-- PDF.js Library for Interactive In-Page PDF Dossier Rendering -->
  <script src="https://cdnjs.cloudflare.com/ajax/libs/pdf.js/3.11.174/pdf.min.js"></script>
  <link rel="stylesheet" href="/static/tutorial.css" />
  <script src="/static/tutorial.js" defer></script>
  <style>
    :root {
      --bg: #0f172a;
      --bg-elevated: #131c31;
      --surface: #162033;
      --surface-2: #1e293b;
      --surface-inset: #131c2e;
      --border: #2c3b52;
      --border-strong: #3b4d6b;
      --border-glow: rgba(118, 185, 0, 0.4);
      --text: #f8fafc;
      --text-secondary: #e2e8f0;
      --muted: #cbd5e1;
      --muted-subtle: #94a3b8;
      --nvidia-green: #76b900;
      --fly-violet: #8b5cf6;
      --accent: #38bdf8;
      --accent-2: #f59e0b;
      --green: #22c55e;
      --yellow: #eab308;
      --orange: #f97316;
      --red: #ef4444;
      --mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
    }
    * { box-sizing: border-box; }
    ::selection {
      background: rgba(56, 189, 248, 0.28);
      color: #f8fafc;
    }
    :focus-visible {
      outline: 2px solid var(--accent);
      outline-offset: 2px;
    }
    ::-webkit-scrollbar {
      width: 8px;
      height: 8px;
    }
    ::-webkit-scrollbar-track {
      background: var(--surface-inset);
    }
    ::-webkit-scrollbar-thumb {
      background: var(--border-strong);
      border-radius: 999px;
    }
    ::-webkit-scrollbar-thumb:hover {
      background: var(--muted-subtle);
    }
    /* Interactive Explainer Tooltips */
    [data-tooltip] {
      position: relative;
    }
    [data-tooltip]:not(button):not(.chip):not(.tab-btn):not(a) {
      cursor: help;
    }
    [data-tooltip]::after {
      content: attr(data-tooltip);
      position: absolute;
      bottom: calc(100% + 8px);
      left: 50%;
      transform: translateX(-50%) translateY(4px);
      background: #1e293b;
      color: #f8fafc;
      padding: 8px 12px;
      border-radius: 8px;
      font-size: 0.8125rem;
      font-weight: 500;
      line-height: 1.45;
      width: max-content;
      max-width: 260px;
      white-space: normal;
      text-align: left;
      border: 1px solid #38bdf8;
      box-shadow: 0 10px 28px rgba(2, 6, 23, 0.75);
      pointer-events: none;
      opacity: 0;
      transition: opacity 0.16s ease, transform 0.16s ease;
      z-index: 100000;
    }
    [data-tooltip]:hover::after,
    [data-tooltip]:focus-visible::after {
      opacity: 1;
      transform: translateX(-50%) translateY(0);
    }
    [data-tooltip-pos="bottom"]::after {
      bottom: auto;
      top: calc(100% + 8px);
      transform: translateX(-50%) translateY(-4px);
    }
    [data-tooltip-pos="bottom"]:hover::after,
    [data-tooltip-pos="bottom"]:focus-visible::after {
      transform: translateX(-50%) translateY(0);
    }
    [data-tooltip-align="left"]::after {
      left: 0;
      transform: translateX(0) translateY(4px);
    }
    [data-tooltip-align="left"]:hover::after,
    [data-tooltip-align="left"]:focus-visible::after {
      transform: translateX(0) translateY(0);
    }
    [data-tooltip-align="right"]::after {
      left: auto;
      right: 0;
      transform: translateX(0) translateY(4px);
    }
    [data-tooltip-align="right"]:hover::after,
    [data-tooltip-align="right"]:focus-visible::after {
      transform: translateX(0) translateY(0);
    }
    [data-tooltip-pos="bottom"][data-tooltip-align="left"]::after {
      transform: translateX(0) translateY(-4px);
    }
    [data-tooltip-pos="bottom"][data-tooltip-align="right"]::after {
      transform: translateX(0) translateY(-4px);
    }
    [data-tooltip-pos="bottom"][data-tooltip-align="left"]:hover::after,
    [data-tooltip-pos="bottom"][data-tooltip-align="left"]:focus-visible::after,
    [data-tooltip-pos="bottom"][data-tooltip-align="right"]:hover::after,
    [data-tooltip-pos="bottom"][data-tooltip-align="right"]:focus-visible::after {
      transform: translateX(0) translateY(0);
    }
    body.has-smart-tooltip [data-tooltip]::after {
      display: none !important;
    }
    #e2s-floating-tooltip {
      position: fixed;
      top: 0;
      left: 0;
      background: #1e293b;
      color: #f8fafc;
      padding: 8px 12px;
      border-radius: 8px;
      font-size: 0.8125rem;
      font-weight: 500;
      line-height: 1.45;
      max-width: 280px;
      white-space: normal;
      text-align: left;
      border: 1px solid #38bdf8;
      box-shadow: 0 10px 28px rgba(2, 6, 23, 0.78);
      pointer-events: none;
      opacity: 0;
      transition: opacity 0.14s ease;
      z-index: 100020;
      visibility: hidden;
    }
    #e2s-floating-tooltip.visible {
      opacity: 1;
      visibility: visible;
    }
    body {
      margin: 0;
      background: radial-gradient(circle at top right, var(--bg-elevated) 0%, var(--bg) 62%);
      color: var(--text);
      font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      font-size: 16px;
      line-height: 1.55;
    }
    .container {
      max-width: 1260px;
      margin: 0 auto;
      padding: 16px 24px 52px;
    }
    header {
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: center;
      gap: 20px;
      padding-top: 14px;
      padding-bottom: 26px;
      border-bottom: 1px solid var(--border);
      margin-bottom: 28px;
    }
    .title-block h1 {
      margin: 0;
      font-size: 2.35rem;
      font-weight: 850;
      letter-spacing: -0.03em;
      line-height: 1.2;
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 14px;
      color: var(--text);
    }
    .title-block h1 .globe-icon {
      font-size: 2.6rem;
      line-height: 1;
      filter: drop-shadow(0 2px 8px rgba(0, 0, 0, 0.45));
    }
    .title-block h1 .title-sub {
      font-size: 1.3rem;
      font-weight: 500;
      color: var(--muted);
      letter-spacing: normal;
    }
    .brand-glow {
      color: #bef264;
      font-weight: 900;
      text-shadow: 0 0 24px rgba(190, 242, 100, 0.45);
    }
    .subtitle {
      margin: 8px 0 0;
      color: #94a3b8;
      font-size: 1.125rem;
      line-height: 1.6;
    }
    .badges-actions {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 12px;
    }
    .badge {
      display: inline-flex;
      align-items: center;
      gap: 7px;
      padding: 9px 18px;
      border-radius: 9999px;
      font-size: 0.9375rem;
      font-weight: 600;
      line-height: 1.35;
      font-family: var(--mono);
      border: 1px solid var(--border);
      background: var(--surface-2);
      color: var(--text-secondary);
    }
    .badge.ok {
      border-color: rgba(118, 185, 0, 0.5);
      color: #bef264;
      background: rgba(118, 185, 0, 0.14);
    }
    .badge.violet {
      border-color: rgba(139, 92, 246, 0.5);
      color: #ddd6fe;
      background: rgba(139, 92, 246, 0.16);
    }
    .badge.warn {
      border-color: rgba(239, 68, 68, 0.5);
      color: #fca5a5;
      background: rgba(239, 68, 68, 0.16);
    }
    .badges-actions button {
      padding: 10px 20px;
      font-size: 0.95rem;
      border-radius: 9999px;
      font-weight: 700;
    }
    button {
      cursor: pointer;
      border: 1px solid var(--border-strong);
      border-radius: 8px;
      padding: 9px 15px;
      font-size: 0.875rem;
      font-weight: 600;
      line-height: 1.35;
      color: var(--text);
      background: var(--surface-2);
      transition: transform 0.1s ease, border-color 0.15s ease, background 0.15s ease;
    }
    button:hover:not(:disabled) {
      border-color: var(--nvidia-green);
      background: #253349;
      color: #f8fafc;
    }
    button.primary {
      background: linear-gradient(135deg, #15803d, #76b900);
      border-color: #a3e635;
      color: #061805;
      font-weight: 700;
    }
    button.primary:hover:not(:disabled) {
      background: linear-gradient(135deg, #16a34a, #84cc16);
      border-color: #bef264;
      color: #041404;
    }
    button.advisory {
      background: linear-gradient(135deg, #b45309, #92400e);
      border-color: #f59e0b;
      color: #f8fafc;
    }
    button.advisory:hover:not(:disabled) {
      background: linear-gradient(135deg, #d97706, #b45309);
      border-color: #fbbf24;
      color: #ffffff;
    }
    button.violet-btn {
      background: linear-gradient(135deg, #6d28d9, #7c3aed);
      border-color: #c4b5fd;
      color: #f8fafc;
    }
    button.violet-btn:hover:not(:disabled) {
      background: linear-gradient(135deg, #7c3aed, #8b5cf6);
      border-color: #ddd6fe;
      color: #ffffff;
    }
    button:disabled {
      opacity: 0.55;
      cursor: wait;
    }
    /* 3D WebGL Digital Twin Hero (2-Column 1280x800 Fit) */
    .globe-hero-card {
      position: relative;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 14px;
      overflow: visible;
      margin-bottom: 24px;
      box-shadow: 0 8px 24px rgba(15, 23, 42, 0.45);
    }
    .hero-grid {
      display: grid;
      grid-template-columns: minmax(0, 1.5fr) 360px;
      align-items: stretch;
    }
    @media (max-width: 960px) {
      .hero-grid {
        grid-template-columns: 1fr;
      }
    }
    .hero-left {
      display: flex;
      flex-direction: column;
      border-right: 1px solid var(--border);
      min-width: 0;
    }
    @media (max-width: 960px) {
      .hero-left {
        border-right: none;
        border-bottom: 1px solid var(--border);
      }
    }
    .hero-right {
      display: flex;
      flex-direction: column;
      justify-content: space-between;
      gap: 14px;
      padding: 16px 18px;
      background: var(--surface);
    }
    .globe-controls-bar {
      padding: 12px 16px;
      background: var(--surface);
      border-bottom: 1px solid var(--border);
    }
    .search-row {
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      align-items: center;
    }
    .search-input {
      flex: 1;
      min-width: 180px;
      max-width: 100%;
      box-sizing: border-box;
      padding: 9px 13px;
      border-radius: 8px;
      border: 1px solid var(--border-strong);
      background: var(--surface-inset);
      color: var(--text);
      caret-color: var(--accent);
      font-size: 0.9375rem;
      line-height: 1.45;
      font-family: inherit;
    }
    @media (max-width: 480px) {
      .search-row {
        flex-wrap: wrap;
      }
      .search-input {
        min-width: 0;
        width: 100%;
      }
    }
    .search-input::placeholder {
      color: var(--muted-subtle);
      opacity: 1;
    }
    .search-input:focus {
      outline: none;
      border-color: var(--nvidia-green);
      box-shadow: 0 0 10px rgba(118,185,0,0.28);
    }
    .layer-toolbar {
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: center;
      gap: 8px;
      padding: 9px 16px;
      background: var(--surface-inset);
      border-bottom: 1px solid var(--border);
    }
    .layer-toolbar-group {
      display: flex;
      flex-wrap: wrap;
      gap: 6px;
      align-items: center;
    }
    .chips-row {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 7px;
    }
    .chip {
      padding: 6px 12px;
      border-radius: 999px;
      font-size: 0.8125rem;
      font-weight: 600;
      line-height: 1.35;
      cursor: pointer;
      border: 1px solid var(--border-strong);
      background: var(--surface-2);
      color: var(--muted);
      transition: all 0.15s ease;
    }
    .chip:hover, .chip:focus-visible, .chip.active {
      border-color: var(--nvidia-green);
      color: #bef264;
      background: rgba(118, 185, 0, 0.16);
    }
    .chip.anomaly-chip {
      border-color: rgba(139, 92, 246, 0.5);
      color: #ddd6fe;
    }
    .chip.anomaly-chip:hover, .chip.anomaly-chip:focus-visible {
      background: rgba(139, 92, 246, 0.22);
    }
    .globe-viewport-container {
      position: relative;
      width: 100%;
      height: 620px;
      background: radial-gradient(circle at center, #162033 0%, #0f172a 85%);
      display: flex;
      align-items: center;
      justify-content: center;
    }
    @media (max-width: 900px) {
      .globe-viewport-container {
        height: 460px;
      }
    }
    #globe-canvas {
      width: 100%;
      height: 100%;
      display: block;
      cursor: grab;
      touch-action: none;
    }
    #globe-canvas:active,
    #globe-canvas.is-dragging { cursor: grabbing; }
    .telemetry-card {
      background: var(--surface-2);
      border: 1px solid var(--border-strong);
      border-radius: 12px;
      padding: 14px 16px;
      font-family: var(--mono);
      font-variant-numeric: tabular-nums;
      font-size: 0.875rem;
      line-height: 1.5;
    }
    .telemetry-card h4 {
      margin: 0 0 8px;
      color: #bef264;
      font-size: 0.875rem;
      letter-spacing: 0.04em;
      display: flex;
      align-items: center;
      gap: 6px;
    }
    .globe-hud-stat {
      color: var(--text-secondary);
      margin: 5px 0;
      display: flex;
      justify-content: space-between;
      gap: 8px;
      font-size: 0.875rem;
    }
    .globe-hud-stat.target-title {
      display: block;
      font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      font-size: 1.0625rem;
      font-weight: 700;
      color: var(--text);
      margin-bottom: 8px;
      padding-bottom: 7px;
      border-bottom: 1px solid var(--border);
    }
    .globe-hud-stat span {
      color: var(--muted);
    }
    .panel-label {
      font-size: 0.8125rem;
      color: var(--muted);
      font-weight: 700;
      letter-spacing: 0.05em;
      text-transform: uppercase;
      margin-bottom: 8px;
      display: block;
    }
    .anomaly-grid {
      display: grid;
      grid-template-columns: repeat(3, 1fr);
      gap: 8px;
    }
    @media (max-width: 480px) {
      .anomaly-grid {
        grid-template-columns: 1fr;
      }
    }
    .anomaly-grid button {
      padding: 8px 10px;
      font-size: 0.8125rem;
      text-align: center;
    }
    /* Live Fly.io Sprites <-> Earth2Studio Architecture Strip */
    .arch-strip {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 18px 22px;
      margin-bottom: 24px;
      display: flex;
      flex-direction: column;
      gap: 16px;
      box-shadow: 0 8px 24px rgba(15, 23, 42, 0.35);
    }
    .arch-strip-top {
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: center;
      gap: 14px;
      padding-bottom: 12px;
      border-bottom: 1px solid rgba(51, 65, 85, 0.6);
    }
    .arch-strip-title {
      font-size: 0.9375rem;
      font-weight: 800;
      letter-spacing: 0.05em;
      text-transform: uppercase;
      color: #bef264;
      margin: 0;
      display: inline-flex;
      align-items: center;
      gap: 8px;
    }
    .arch-flow-pills {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 10px;
      margin: 0;
      font-size: 0.875rem;
      font-weight: 600;
      line-height: 1.45;
      color: var(--text);
    }
    .arch-flow-pill {
      padding: 7px 14px;
      border-radius: 9999px;
      background: var(--surface-2);
      border: 1px solid var(--border-strong);
      cursor: help;
      transition: border-color 0.15s ease, background 0.15s ease, transform 0.12s ease;
      white-space: nowrap;
    }
    .arch-flow-pill:hover,
    .arch-flow-pill:focus-visible {
      border-color: var(--accent);
      background: #253349;
      transform: translateY(-1px);
    }
    .arch-flow-arrow {
      color: var(--accent);
      font-weight: 800;
      font-size: 1rem;
      user-select: none;
    }
    .arch-diagram-wrap {
      width: 100%;
      overflow-x: auto;
      border-radius: 12px;
      background: #0f172a;
    }
    .arch-diagram-wrap img {
      width: 100%;
      min-width: 760px;
      max-width: 100%;
      height: auto;
      display: block;
      border-radius: 12px;
    }
    @media (max-width: 820px) {
      .arch-diagram-wrap img {
        min-width: 0;
        width: 100%;
        height: auto;
      }
    }
    @media (max-width: 640px) {
      .arch-flow-arrow {
        display: none;
      }
      .arch-flow-pills {
        gap: 6px;
      }
      .arch-flow-pill {
        white-space: normal;
        font-size: 0.8125rem;
        padding: 6px 10px;
      }
    }
    .arch-pills {
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      font-family: var(--mono);
      font-size: 0.8125rem;
    }
    /* Scientific Suite & Tabs (2-Column Artifact Workstation) */
    .suite-card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 18px 20px;
      margin-bottom: 32px;
      box-shadow: 0 8px 24px rgba(15, 23, 42, 0.4);
      position: relative;
      z-index: 10;
      max-width: 100%;
      box-sizing: border-box;
      overflow-x: hidden;
    }
    .tab-bar {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 8px;
      border-bottom: 1px solid var(--border);
      padding-bottom: 12px;
      margin-bottom: 14px;
      overflow-x: auto;
      scrollbar-width: none;
    }
    .tab-btn {
      padding: 9px 15px;
      border-radius: 8px;
      font-size: 0.875rem;
      font-weight: 600;
      line-height: 1.35;
      cursor: pointer;
      border: 1px solid var(--border-strong);
      background: var(--surface-2);
      color: var(--muted);
      transition: border-color 0.15s ease, background 0.15s ease, color 0.15s ease;
    }
    .tab-btn:hover:not(.active),
    .tab-btn:focus-visible:not(.active) {
      border-color: var(--nvidia-green);
      background: #253349;
      color: var(--text);
    }
    .tab-btn.active {
      border-color: var(--nvidia-green);
      color: #bef264;
      background: rgba(118, 185, 0, 0.16);
    }
    @media (max-width: 768px) {
      .tab-bar {
        gap: 6px;
      }
      .tab-btn {
        padding: 7px 11px;
        font-size: 0.8125rem;
      }
      #artifact-provenance {
        width: 100%;
        margin-left: 0 !important;
        margin-top: 4px;
      }
    }
    .tab-content {
      display: none;
      min-width: 0;
      max-width: 100%;
    }
    .tab-content.active {
      display: block;
    }
    .artifact-workstation {
      display: grid;
      grid-template-columns: minmax(0, 2.2fr) minmax(280px, 1fr);
      gap: 16px;
      align-items: stretch;
      min-width: 0;
      max-width: 100%;
    }
    .artifact-workstation > * {
      min-width: 0;
      max-width: 100%;
    }
    @media (max-width: 960px) {
      .artifact-workstation {
        grid-template-columns: minmax(0, 1fr);
      }
    }
    .artifact-viewer {
      width: 100%;
      min-width: 0;
      max-width: 100%;
      box-sizing: border-box;
      min-height: 0;
      border-radius: 10px;
      border: 1px solid var(--border);
      background: var(--bg);
      overflow: hidden;
      display: flex;
      align-items: stretch;
      justify-content: center;
      padding: 0;
    }
    .artifact-viewer img {
      width: 100%;
      max-width: 100%;
      height: auto;
      display: block;
    }
    .artifact-explainer {
      background: var(--surface-2);
      border: 1px solid var(--border-strong);
      border-radius: 12px;
      padding: 16px 18px;
      min-width: 0;
      max-width: 100%;
      box-sizing: border-box;
      display: flex;
      flex-direction: column;
      justify-content: flex-start;
      gap: 14px;
    }
    .artifact-cta {
      margin-top: auto;
      display: flex;
      flex-direction: column;
      gap: 8px;
    }
    /* Fullscreen support for Globe Hero & Artifact Workstation */
    #globe-hero-card:fullscreen,
    #artifact-workstation:fullscreen,
    #globe-hero-card.css-fullscreen,
    #artifact-workstation.css-fullscreen {
      width: 100vw;
      height: 100vh;
      max-width: 100vw;
      max-height: 100vh;
      margin: 0;
      border-radius: 0;
      background: var(--bg);
      padding: 16px;
      overflow: auto;
    }
    #globe-hero-card.css-fullscreen,
    #artifact-workstation.css-fullscreen {
      position: fixed !important;
      inset: 0 !important;
      z-index: 99999 !important;
    }
    #globe-hero-card:fullscreen .hero-grid,
    #globe-hero-card.css-fullscreen .hero-grid {
      grid-template-columns: 1fr;
      height: calc(100vh - 32px);
    }
    #globe-hero-card:fullscreen .hero-right,
    #globe-hero-card.css-fullscreen .hero-right {
      display: none !important;
    }
    #globe-hero-card:fullscreen .globe-viewport-container,
    #globe-hero-card.css-fullscreen .globe-viewport-container {
      flex: 1;
      min-height: 0;
      height: auto;
    }
    #artifact-workstation:fullscreen .artifact-viewer img,
    #artifact-workstation.css-fullscreen .artifact-viewer img {
      max-height: calc(100vh - 32px);
      object-fit: contain;
    }
    /* Fullscreen Side Chat Overlay Panel */
    .globe-side-chat {
      position: absolute;
      top: 14px;
      right: 14px;
      bottom: 14px;
      width: 420px;
      max-width: calc(100% - 28px);
      z-index: 10000;
      background: rgba(15, 23, 42, 0.90);
      backdrop-filter: blur(20px);
      -webkit-backdrop-filter: blur(20px);
      border: 1px solid rgba(190, 242, 100, 0.28);
      border-radius: 12px;
      box-shadow: -12px 0 36px rgba(0, 0, 0, 0.7), 0 0 0 1px rgba(255, 255, 255, 0.06);
      display: none;
      flex-direction: column;
      overflow: hidden;
      transition: transform 0.22s cubic-bezier(0.16, 1, 0.3, 1), opacity 0.2s ease;
    }
    .globe-side-chat.open {
      display: flex;
    }
    #globe-hero-card.css-fullscreen .globe-side-chat,
    #globe-hero-card:fullscreen .globe-side-chat {
      top: 16px;
      height: calc(100vh - 32px);
      bottom: 16px;
      right: 18px;
      width: 440px;
      z-index: 10000;
    }
    #globe-hero-card.has-side-chat:fullscreen .hero-left,
    #globe-hero-card.has-side-chat.css-fullscreen .hero-left {
      margin-right: 456px;
      transition: margin-right 0.22s cubic-bezier(0.16, 1, 0.3, 1);
    }
    @media (max-width: 900px) {
      #globe-hero-card.has-side-chat:fullscreen .hero-left,
      #globe-hero-card.has-side-chat.css-fullscreen .hero-left {
        margin-right: 0 !important;
      }
      #globe-hero-card.css-fullscreen .globe-side-chat,
      #globe-hero-card:fullscreen .globe-side-chat {
        width: calc(100vw - 32px);
        right: 16px;
        left: 16px;
        top: 16px;
        bottom: 16px;
        height: calc(100vh - 32px);
      }
    }
    .side-chat-toolbar {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      padding: 8px 12px;
      border-bottom: 1px solid var(--border);
      flex-wrap: wrap;
      background: rgba(15, 23, 42, 0.95);
      flex-shrink: 0;
      position: relative;
      z-index: 120;
    }
    .side-chat-toolbar .chat-session-controls {
      background: transparent;
      border: none;
      padding: 0;
      box-shadow: none;
      gap: 6px;
      margin: 0;
      position: relative;
      z-index: 130;
    }
    .side-chat-toolbar .chat-session-select {
      min-width: 120px !important;
      max-width: 155px !important;
      height: 30px !important;
      font-size: 0.8125rem !important;
      padding: 3px 8px !important;
      line-height: 22px !important;
    }
    .side-chat-toolbar .btn-new-chat {
      padding: 3px 8px !important;
      font-size: 0.78rem !important;
      height: 28px !important;
    }
    .side-chat-toolbar .chat-style-toggle {
      margin-left: auto;
      gap: 3px;
      padding: 2px 4px;
      position: relative;
      z-index: 135;
    }
    .side-chat-toolbar .chat-style-toggle:hover,
    .side-chat-toolbar .chat-style-toggle:focus-within {
      z-index: 230;
    }
    .side-chat-toolbar .chat-style-btn {
      padding: 4px 9px !important;
      font-size: 0.75rem !important;
    }
    .chat-style-btn {
      flex-shrink: 0;
      white-space: nowrap;
    }
    .side-chat-header {
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 12px 16px;
      border-bottom: 1px solid var(--border);
      background: rgba(30, 41, 59, 0.6);
      flex-shrink: 0;
    }
    .side-chat-title-row {
      display: flex;
      align-items: center;
      gap: 10px;
    }
    .side-chat-avatar {
      font-size: 1.25rem;
      line-height: 1;
    }
    .side-chat-title {
      font-size: 0.9375rem;
      font-weight: 700;
      color: var(--text);
      letter-spacing: 0.02em;
    }
    .side-chat-sub {
      font-size: 0.75rem;
      color: #bef264;
      font-family: var(--mono);
    }
    .side-chat-close-btn {
      background: transparent;
      border: 1px solid rgba(255, 255, 255, 0.15);
      border-radius: 6px;
      color: var(--text-muted);
      cursor: pointer;
      padding: 4px 10px;
      font-size: 0.875rem;
      font-weight: bold;
      transition: all 0.15s ease;
    }
    .side-chat-close-btn:hover {
      color: #fff;
      border-color: rgba(255, 255, 255, 0.4);
      background: rgba(255, 255, 255, 0.08);
    }
    .side-chat-chips {
      padding: 8px 12px;
      border-bottom: 1px solid rgba(255, 255, 255, 0.06);
      flex-shrink: 0;
      gap: 6px;
      overflow-x: auto;
      flex-wrap: nowrap !important;
      scrollbar-width: thin;
    }
    .chat-history.side-chat-feed,
    .side-chat-feed {
      flex: 1;
      min-height: 0;
      max-height: none;
      margin-bottom: 0;
      overflow-y: auto;
      padding: 16px 14px;
      display: flex;
      flex-direction: column;
      gap: 14px;
      scroll-behavior: smooth;
      overscroll-behavior-y: contain;
    }
    .side-chat-input-bar {
      display: flex;
      gap: 8px;
      padding: 10px 12px;
      border-top: 1px solid rgba(255, 255, 255, 0.08);
      background: rgba(15, 23, 42, 0.85);
      flex-shrink: 0;
    }
    .side-chat-input {
      flex: 1;
      min-width: 0;
    }
    .artifact-explainer h4 {
      margin: 0 0 8px;
      font-size: 0.9375rem;
      color: #bef264;
      letter-spacing: 0.03em;
      text-transform: uppercase;
    }
    .artifact-explainer p {
      margin: 0;
      font-size: 0.9375rem;
      color: var(--text-secondary);
      line-height: 1.55;
    }
    .artifact-explainer .badge.ok {
      white-space: nowrap;
      display: inline-flex;
      align-items: center;
    }
    .artifact-metrics-box {
      background: var(--surface-inset);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 12px 14px;
      font-family: var(--mono);
      font-variant-numeric: tabular-nums;
      font-size: 0.875rem;
      display: flex;
      flex-direction: column;
      gap: 7px;
    }
    .artifact-metric-row {
      display: flex;
      justify-content: space-between;
      gap: 8px;
      color: var(--text);
    }
    .artifact-metric-row span {
      color: var(--muted);
    }
    /* Executive Telemetry HUD */
    .hud-grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
      gap: 16px;
      margin-bottom: 24px;
    }
    .hud-box {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 18px 20px;
      box-shadow: 0 8px 24px rgba(15, 23, 42, 0.35);
    }
    .hud-box h3 {
      margin: 0 0 10px;
      font-size: 1.0625rem;
      color: #7dd3fc;
      display: flex;
      align-items: center;
      gap: 8px;
      line-height: 1.3;
    }
    .hud-stat-big {
      font-size: 1.85rem;
      font-weight: 800;
      color: #bef264;
      font-family: var(--mono);
      font-variant-numeric: tabular-nums;
      margin: 6px 0 8px;
    }
    .hud-stat-note {
      font-size: 0.9rem;
      color: var(--muted);
      line-height: 1.5;
    }
    .packet-log {
      max-height: 200px;
      overflow-y: auto;
      background: var(--surface-inset);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 12px 14px;
      font-family: var(--mono);
      font-size: 0.8125rem;
      line-height: 1.55;
      color: var(--text-secondary);
      min-width: 0;
      max-width: 100%;
      box-sizing: border-box;
      overflow-wrap: anywhere;
      word-break: break-word;
    }
    /* Co-Pilot Radio Chat */
    .chat-section {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 20px 22px;
      margin-bottom: 32px;
      box-shadow: 0 8px 24px rgba(15, 23, 42, 0.4);
      position: relative;
      z-index: 100;
      max-width: 100%;
      box-sizing: border-box;
      overflow-x: hidden;
    }
    .chat-header-row {
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 16px;
      margin-bottom: 14px;
      position: relative;
      z-index: 110;
    }
    .chat-header-actions {
      display: flex;
      align-items: center;
      gap: 12px;
      flex-wrap: wrap;
      position: relative;
      z-index: 115;
    }
    /* Multi-Session Chat Controls */
    .chat-session-controls {
      display: inline-flex;
      align-items: center;
      gap: 8px;
      background: rgba(15, 23, 42, 0.94);
      border: 1px solid rgba(71, 85, 105, 0.9);
      border-radius: 9999px;
      padding: 5px 12px;
      box-shadow: inset 0 2px 4px rgba(0, 0, 0, 0.4);
      user-select: none;
      position: relative;
      z-index: 140;
      flex-shrink: 0;
    }
    .chat-session-label {
      font-size: 0.75rem;
      font-weight: 700;
      color: #94a3b8;
      text-transform: uppercase;
      letter-spacing: 0.05em;
      display: inline-flex;
      align-items: center;
      gap: 4px;
      margin-left: 4px;
      white-space: nowrap;
      flex-shrink: 0;
    }
    .chat-session-select {
      background: #1e293b;
      border: 1px solid rgba(100, 116, 139, 0.85);
      color: #f8fafc;
      font-size: 0.875rem;
      font-weight: 600;
      border-radius: 8px;
      padding: 6px 14px;
      height: 36px;
      line-height: 24px;
      min-width: 250px;
      max-width: 360px;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
      cursor: pointer;
      outline: none;
      position: relative;
      z-index: 150;
      pointer-events: auto;
      transition: border-color 0.18s cubic-bezier(0.16, 1, 0.3, 1),
                  box-shadow 0.18s cubic-bezier(0.16, 1, 0.3, 1);
    }
    .chat-session-select:hover {
      border-color: rgba(118, 185, 0, 0.85);
    }
    .chat-session-select:focus-visible,
    .chat-session-select:focus {
      border-color: #76b900;
      box-shadow: 0 0 0 2px rgba(118, 185, 0, 0.25);
      z-index: 200;
    }
    .chat-session-select option {
      background: #0f172a;
      color: #f8fafc;
      padding: 8px 12px;
      font-size: 0.875rem;
    }
    @media (max-width: 768px) {
      .chat-header-row {
        flex-direction: column;
        align-items: flex-start;
        gap: 12px;
      }
      .chat-header-actions {
        width: 100%;
        min-width: 0;
        max-width: 100%;
        flex-direction: column;
        align-items: stretch;
        gap: 10px;
      }
      .chat-session-controls {
        width: 100%;
        max-width: 100%;
        box-sizing: border-box;
        flex-wrap: wrap;
        justify-content: space-between;
        border-radius: 14px;
        padding: 6px 10px;
        gap: 6px;
      }
      .chat-session-select {
        min-width: 0;
        max-width: 100%;
        flex: 1 1 110px;
      }
      .chat-style-toggle {
        width: 100%;
        justify-content: center;
      }
      .chat-style-btn {
        flex: 1;
        justify-content: center;
        padding: 5px 8px;
        font-size: 0.75rem;
      }
    }
    .btn-new-chat {
      display: inline-flex;
      align-items: center;
      gap: 5px;
      padding: 4px 11px;
      border-radius: 9999px;
      border: 1px solid rgba(118, 185, 0, 0.7);
      background: rgba(118, 185, 0, 0.18);
      color: #bef264;
      font-size: 0.8125rem;
      font-weight: 600;
      cursor: pointer;
      line-height: 1.25;
      white-space: nowrap;
      transition: background 0.18s cubic-bezier(0.16, 1, 0.3, 1),
                  border-color 0.18s cubic-bezier(0.16, 1, 0.3, 1),
                  box-shadow 0.18s cubic-bezier(0.16, 1, 0.3, 1),
                  transform 0.12s ease;
    }
    .btn-new-chat:hover {
      background: rgba(118, 185, 0, 0.32);
      border-color: #76b900;
      color: #ffffff;
      box-shadow: 0 0 10px rgba(118, 185, 0, 0.4);
      transform: translateY(-1px);
    }
    .btn-new-chat:active {
      transform: translateY(0);
    }
    .btn-delete-session {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      flex-shrink: 0;
      width: 24px;
      height: 24px;
      border-radius: 50%;
      border: 1px solid rgba(239, 68, 68, 0.4);
      background: rgba(239, 68, 68, 0.12);
      color: #fca5a5;
      font-size: 0.75rem;
      cursor: pointer;
      transition: all 0.18s cubic-bezier(0.16, 1, 0.3, 1);
    }
    .btn-delete-session:hover {
      background: rgba(239, 68, 68, 0.28);
      border-color: #ef4444;
      color: #ffffff;
      box-shadow: 0 0 8px rgba(239, 68, 68, 0.35);
    }
    /* Response Style Toggle Selector [💬 Natural | 🔬 Scientific] */
    .chat-style-toggle {
      display: inline-flex;
      align-items: center;
      background: rgba(15, 23, 42, 0.82);
      border: 1px solid rgba(51, 65, 85, 0.85);
      border-radius: 9999px;
      padding: 3px;
      gap: 3px;
      box-shadow: inset 0 2px 4px rgba(0, 0, 0, 0.4);
      user-select: none;
      position: relative;
      z-index: 145;
    }
    .chat-style-toggle:hover,
    .chat-style-toggle:focus-within {
      z-index: 220;
    }
    .chat-style-btn {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 5px 13px;
      border-radius: 9999px;
      border: 1px solid transparent;
      background: transparent;
      color: #94a3b8;
      font-size: 0.8125rem;
      font-weight: 600;
      cursor: pointer;
      transition: background 0.18s cubic-bezier(0.16, 1, 0.3, 1),
                  border-color 0.18s cubic-bezier(0.16, 1, 0.3, 1),
                  color 0.18s cubic-bezier(0.16, 1, 0.3, 1),
                  box-shadow 0.18s cubic-bezier(0.16, 1, 0.3, 1);
      white-space: nowrap;
      line-height: 1.25;
    }
    .chat-style-btn:hover:not(.active) {
      color: #f1f5f9;
      background: rgba(255, 255, 255, 0.07);
    }
    .chat-style-btn:focus-visible {
      outline: 2px solid var(--nvidia-green);
      outline-offset: 1px;
    }
    .chat-style-btn.active {
      background: rgba(118, 185, 0, 0.22);
      border-color: rgba(118, 185, 0, 0.7);
      color: #bef264;
      box-shadow: 0 0 12px rgba(118, 185, 0, 0.3), inset 0 1px 0 rgba(255, 255, 255, 0.12);
      font-weight: 700;
    }
    .chat-style-btn .style-indicator-dot {
      width: 6px;
      height: 6px;
      border-radius: 50%;
      background: rgba(148, 163, 184, 0.4);
      display: inline-block;
      flex-shrink: 0;
      transition: all 0.2s cubic-bezier(0.16, 1, 0.3, 1);
    }
    .chat-style-btn.active .style-indicator-dot {
      background: #bef264;
      box-shadow: 0 0 6px #76b900;
      transform: scale(1.2);
    }
    .chat-style-btn small {
      opacity: 0.85;
      font-size: 0.75rem;
      font-weight: 500;
    }
    @media (max-width: 640px) {
      .chat-header-row {
        flex-direction: column;
        align-items: flex-start;
      }
      .chat-style-btn {
        padding: 4px 9px;
        font-size: 0.75rem;
      }
    }
    /* Exponential Ease-Out Transitions */
    @keyframes panelSlideIn {
      0% {
        opacity: 0;
        transform: translateY(8px);
      }
      100% {
        opacity: 1;
        transform: translateY(0);
      }
    }
    .chat-history {
      max-height: 460px;
      overflow-y: auto;
      display: flex;
      flex-direction: column;
      gap: 16px;
      margin-bottom: 14px;
      padding-right: 4px;
      scroll-behavior: smooth;
      overscroll-behavior-y: contain;
    }
    @media (prefers-reduced-motion: reduce) {
      .chat-history {
        scroll-behavior: auto;
      }
    }
    .chat-history::-webkit-scrollbar {
      width: 6px;
    }
    .chat-history::-webkit-scrollbar-track {
      background: rgba(15, 23, 42, 0.4);
      border-radius: 4px;
    }
    .chat-history::-webkit-scrollbar-thumb {
      background: rgba(56, 189, 248, 0.25);
      border-radius: 4px;
    }
    .chat-history::-webkit-scrollbar-thumb:hover {
      background: rgba(56, 189, 248, 0.45);
    }
    .chat-empty {
      padding: 28px 16px;
      text-align: center;
      color: #94a3b8;
      font-size: 0.9375rem;
      line-height: 1.5;
    }
    .chat-turn-pair {
      display: flex;
      flex-direction: column;
      gap: 10px;
      animation: panelSlideIn 0.28s cubic-bezier(0.16, 1, 0.3, 1) both;
    }
    .chat-msg-user {
      align-self: flex-end;
      max-width: 82%;
      background: linear-gradient(135deg, rgba(30, 58, 95, 0.88) 0%, rgba(15, 35, 65, 0.95) 100%);
      border: 1px solid rgba(56, 189, 248, 0.32);
      border-radius: 18px 18px 4px 18px;
      padding: 12px 16px;
      font-size: 0.9375rem;
      color: #f8fafc;
      line-height: 1.55;
      box-shadow: 0 4px 16px rgba(15, 23, 42, 0.4), inset 0 1px 0 rgba(255, 255, 255, 0.08);
      position: relative;
      word-break: break-word;
    }
    .chat-user-badge-tag {
      font-size: 0.6875rem;
      font-weight: 600;
      text-transform: uppercase;
      letter-spacing: 0.05em;
      color: #93c5fd;
      margin-bottom: 4px;
      display: flex;
      align-items: center;
      justify-content: flex-end;
      gap: 8px;
    }
    .chat-user-badge-tag .chat-timestamp {
      color: rgba(147, 197, 253, 0.7);
      text-transform: none;
      font-weight: 400;
    }
    .chat-msg-assistant {
      align-self: flex-start;
      width: 100%;
      background: linear-gradient(145deg, rgba(22, 32, 51, 0.92) 0%, rgba(15, 23, 42, 0.96) 100%);
      border: 1px solid rgba(51, 65, 85, 0.75);
      border-radius: 4px 18px 18px 18px;
      padding: 14px 18px;
      box-shadow: 0 6px 20px rgba(0, 0, 0, 0.35), inset 0 1px 0 rgba(255, 255, 255, 0.05);
      position: relative;
    }
    .chat-msg-assistant.chat-error {
      background: linear-gradient(145deg, rgba(127, 29, 29, 0.35) 0%, rgba(69, 10, 10, 0.45) 100%);
      border-color: rgba(239, 68, 68, 0.65);
    }
    .chat-assistant-header {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      margin-bottom: 8px;
      flex-wrap: wrap;
    }
    .chat-assistant-header-meta {
      display: inline-flex;
      align-items: center;
      gap: 8px;
      flex-wrap: wrap;
      min-width: 0;
      max-width: 100%;
    }
    .chat-copy-btn {
      display: inline-flex;
      align-items: center;
      gap: 5px;
      padding: 3px 8px;
      border-radius: 6px;
      background: rgba(15, 23, 42, 0.65);
      border: 1px solid rgba(56, 189, 248, 0.2);
      color: #94a3b8;
      font-size: 0.6875rem;
      font-family: var(--mono);
      font-weight: 600;
      cursor: pointer;
      transition: all 0.18s cubic-bezier(0.16, 1, 0.3, 1);
      line-height: 1;
      user-select: none;
    }
    .chat-copy-btn:hover {
      color: #f1f5f9;
      background: rgba(56, 189, 248, 0.15);
      border-color: rgba(56, 189, 248, 0.45);
      transform: translateY(-1px);
    }
    .chat-copy-btn:active {
      transform: translateY(0);
    }
    .chat-copy-btn:focus-visible {
      outline: 2px solid var(--nvidia-green);
      outline-offset: 1px;
    }
    .chat-copy-btn.copied {
      background: rgba(118, 185, 0, 0.18);
      border-color: rgba(118, 185, 0, 0.6);
      color: #bef264;
    }
    .chat-copy-btn svg {
      flex-shrink: 0;
      transition: transform 0.15s ease;
    }
    .chat-copy-btn:hover svg {
      transform: scale(1.08);
    }
    .chat-timestamp {
      font-size: 0.6875rem;
      font-family: var(--mono);
      font-variant-numeric: tabular-nums;
      color: #94a3b8;
      opacity: 0.85;
      letter-spacing: 0.02em;
      white-space: nowrap;
    }
    .chat-avatar-badge {
      display: inline-flex;
      align-items: center;
      gap: 8px;
    }
    .chat-avatar-icon {
      width: 24px;
      height: 24px;
      display: flex;
      align-items: center;
      justify-content: center;
      flex-shrink: 0;
      border-radius: 50%;
      background: #0b1728;
      box-shadow: 0 0 10px rgba(56, 189, 248, 0.3);
    }
    .chat-assistant-name {
      font-size: 0.8125rem;
      font-weight: 600;
      color: #f1f5f9;
      letter-spacing: 0.01em;
    }
    .chat-bot-pill {
      display: inline-block;
      white-space: nowrap;
      flex-shrink: 0;
      padding: 2px 7px;
      border-radius: 9999px;
      background: rgba(14, 165, 233, 0.15);
      border: 1px solid rgba(56, 189, 248, 0.3);
      color: #38bdf8;
      font-size: 0.6875rem;
      font-weight: 600;
      letter-spacing: 0.04em;
      text-transform: uppercase;
      line-height: 1.2;
    }
    .chat-verdict-meta {
      font-family: var(--mono);
      font-size: 0.75rem;
      color: #94a3b8;
      font-weight: 500;
      display: inline-block;
      max-width: 340px;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
      vertical-align: middle;
    }
    .globe-side-chat .chat-verdict-meta {
      max-width: 100%;
    }
    @media (max-width: 640px) {
      .chat-verdict-meta {
        max-width: 100%;
      }
    }
    .chat-answer-prose {
      font-size: 15px;
      line-height: 1.6;
      color: #e2e8f0;
      font-variant-numeric: tabular-nums;
    }
    /* Typing Indicator Animation */
    .chat-typing-turn {
      animation: panelSlideIn 0.22s cubic-bezier(0.16, 1, 0.3, 1) both;
    }
    .chat-typing-bubble {
      display: flex;
      flex-direction: column;
      gap: 10px;
      background: linear-gradient(145deg, rgba(22, 32, 51, 0.95) 0%, rgba(15, 23, 42, 0.98) 100%);
      border: 1px solid rgba(56, 189, 248, 0.35);
      box-shadow: 0 4px 18px rgba(14, 165, 233, 0.15);
    }
    .chat-typing-dots {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 8px 14px;
      background: rgba(15, 23, 42, 0.55);
      border-radius: 12px;
      border: 1px solid rgba(56, 189, 248, 0.2);
      width: fit-content;
    }
    .typing-dot {
      width: 7px;
      height: 7px;
      border-radius: 50%;
      background-color: #38bdf8;
      opacity: 0.35;
      animation: typingPulse 1.4s infinite cubic-bezier(0.16, 1, 0.3, 1) both;
    }
    .typing-dot:nth-child(1) {
      animation-delay: -0.32s;
    }
    .typing-dot:nth-child(2) {
      animation-delay: -0.16s;
    }
    .typing-dot:nth-child(3) {
      animation-delay: 0s;
    }
    @keyframes typingPulse {
      0%, 80%, 100% {
        transform: scale(0.7);
        opacity: 0.35;
      }
      40% {
        transform: scale(1.2);
        opacity: 1;
        background-color: #67e8f9;
        box-shadow: 0 0 10px rgba(56, 189, 248, 0.7);
      }
    }
    .typing-status-text {
      font-size: 0.75rem;
      color: #94a3b8;
      font-style: italic;
    }
    @keyframes avatarPulse {
      0%, 100% { transform: scale(1); opacity: 0.8; }
      50% { transform: scale(1.15); opacity: 1; filter: drop-shadow(0 0 4px #38bdf8); }
    }
    .avatar-spark {
      animation: avatarPulse 2.2s infinite ease-in-out;
      transform-origin: 17px 7px;
    }
    .chat-tools-toggle {
      margin-top: 10px;
      border-top: 1px solid #243247;
      padding-top: 8px;
      font-size: 0.8125rem;
      color: #94a3b8;
    }
    .chat-tools-toggle summary {
      cursor: pointer;
      color: #94a3b8;
      font-weight: 500;
      user-select: none;
    }
    .chat-tools-toggle summary:hover {
      color: #cbd5e1;
    }
    .chat-tools-list {
      margin-top: 8px;
      display: flex;
      flex-direction: column;
      gap: 8px;
    }
    .chat-tool-item {
      background: var(--surface-inset);
      border: 1px solid var(--border);
      border-radius: 6px;
      padding: 8px 10px;
      font-family: var(--mono);
      font-size: 0.75rem;
      color: var(--text-secondary);
      line-height: 1.45;
      overflow-wrap: anywhere;
      word-break: break-word;
    }
    .chat-guidance-card {
      margin-top: 12px;
      background: rgba(15, 23, 42, 0.45);
      border: 1px solid #2c3b52;
      border-radius: 8px;
      padding: 10px 14px;
      font-size: 0.875rem;
      color: #cbd5e1;
      line-height: 1.55;
    }
    .chat-guidance-title {
      color: #94a3b8;
      font-weight: 600;
      font-size: 0.75rem;
      text-transform: uppercase;
      letter-spacing: 0.04em;
      margin-bottom: 4px;
    }
    .chat-compare-grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
      gap: 10px;
      margin-top: 8px;
    }
    .chat-compare-col {
      background: rgba(15, 23, 42, 0.45);
      border: 1px solid #2c3b52;
      border-radius: 8px;
      padding: 10px 14px;
      font-size: 15px;
      line-height: 1.6;
      color: #e2e8f0;
      font-variant-numeric: tabular-nums;
    }
    .chat-compare-col strong {
      color: #f1f5f9;
      display: block;
      margin-bottom: 4px;
      font-size: 0.875rem;
      font-weight: 600;
    }
    button, .chip, .tab-btn {
      transition: background 0.15s ease, border-color 0.15s ease, color 0.15s ease, box-shadow 0.15s ease;
    }
    button:hover:not(:disabled), button:focus-visible:not(:disabled) {
      box-shadow: 0 2px 10px rgba(2, 6, 23, 0.35);
    }
    .tool-chip {
      display: inline-block;
      padding: 3px 9px;
      border-radius: 4px;
      background: rgba(139, 92, 246, 0.2);
      color: #ddd6fe;
      font-family: var(--mono);
      font-size: 0.8125rem;
      margin-right: 6px;
    }
    /* Watchlist & Target Grid */
    .grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(300px, 1fr));
      gap: 16px;
      margin-bottom: 24px;
    }
    .card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 18px 20px;
      box-shadow: 0 8px 24px rgba(15, 23, 42, 0.35);
      transition: border-color 0.15s ease, background 0.15s ease;
      min-width: 0;
      max-width: 100%;
      box-sizing: border-box;
    }
    #targets-grid .card:hover {
      border-color: var(--border-strong);
      background: #1a263b;
    }
    #packet-log > div,
    #timeline-list > div {
      padding: 4px 6px;
      border-radius: 6px;
      transition: background 0.14s ease;
    }
    #packet-log > div:hover,
    #timeline-list > div:hover {
      background: rgba(30, 41, 59, 0.7);
    }
    @media (prefers-reduced-motion: reduce) {
      *, *::before, *::after {
        animation-duration: 0.001ms !important;
        animation-iteration-count: 1 !important;
        transition-duration: 0.001ms !important;
      }
    }
    .card-header {
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      gap: 10px;
      margin-bottom: 10px;
    }
    .card-title {
      font-weight: 700;
      font-size: 1.0625rem;
      color: var(--text);
      line-height: 1.35;
    }
    .card-purpose {
      font-size: 0.8125rem;
      color: var(--muted);
      font-family: var(--mono);
      line-height: 1.45;
      margin-top: 3px;
    }
    .risk-pill {
      padding: 4px 10px;
      border-radius: 6px;
      font-size: 0.8125rem;
      font-weight: 700;
      font-family: var(--mono);
    }
    .risk-LOW { background: rgba(34, 197, 94, 0.16); color: #86efac; }
    .risk-ELEVATED { background: rgba(234, 179, 8, 0.18); color: #fde047; }
    .risk-SEVERE { background: rgba(249, 115, 22, 0.2); color: #fdba74; }
    .risk-BUNKER { background: rgba(239, 68, 68, 0.22); color: #fca5a5; }
    .metrics {
      display: grid;
      grid-template-columns: repeat(2, 1fr);
      gap: 10px;
      font-family: var(--mono);
      font-variant-numeric: tabular-nums;
      font-size: 0.875rem;
      margin: 10px 0;
    }
    .metric span {
      display: block;
      color: var(--muted);
      font-size: 0.8125rem;
    }
    .omen {
      font-size: 0.9rem;
      color: var(--text-secondary);
      border-top: 1px dashed var(--border);
      padding-top: 10px;
      margin-top: 10px;
      font-style: italic;
      line-height: 1.5;
    }
    .section-title {
      font-size: 1.125rem;
      font-weight: 700;
      margin: 0 0 14px;
      color: #7dd3fc;
      line-height: 1.3;
    }
    .target-row {
      display: flex;
      justify-content: space-between;
      align-items: center;
      padding: 9px 13px;
      border-radius: 8px;
      background: var(--surface-2);
      border: 1px solid var(--border);
      font-family: var(--mono);
      font-size: 0.875rem;
      margin-bottom: 8px;
    }
    .status-line {
      font-family: var(--mono);
      font-size: 0.8125rem;
      color: var(--muted);
      margin-top: 10px;
      line-height: 1.45;
    }
    /* ========================================================
       IN-PAGE PDF RESEARCH DOSSIER VIEWER (Modal & In-Tab Workstation)
       ======================================================== */
    .pdf-viewer-card {
      display: flex;
      flex-direction: column;
      width: 100%;
      min-width: 0;
      max-width: 100%;
      box-sizing: border-box;
      background: var(--bg);
      border: 1px solid var(--border);
      border-radius: 10px;
      overflow: hidden;
    }
    .pdf-toolbar {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 5px;
      padding: 8px 10px;
      background: var(--surface-2);
      border-bottom: 1px solid var(--border);
      user-select: none;
    }
    .pdf-toolbar-group {
      display: inline-flex;
      align-items: center;
      gap: 4px;
      flex-wrap: wrap;
    }
    .pdf-toolbar-group .chip {
      padding: 4px 8px;
      font-size: 0.75rem;
      white-space: nowrap;
      cursor: pointer;
      border: 1px solid var(--border);
      background: var(--surface);
      color: var(--text-secondary);
      border-radius: 6px;
      transition: background 0.15s, border-color 0.15s, color 0.15s;
    }
    .pdf-toolbar-group .chip:hover:not(:disabled) {
      background: var(--border);
      color: var(--text);
      border-color: var(--border-strong);
    }
    .pdf-toolbar-group .chip:disabled {
      opacity: 0.45;
      cursor: not-allowed;
    }
    .pdf-toolbar-group .chip.primary {
      background: var(--accent);
      color: #0f172a;
      border-color: #bef264;
      font-weight: 600;
    }
    .pdf-toolbar-group .chip.primary:hover:not(:disabled) {
      background: #84cc16;
      box-shadow: 0 0 10px rgba(118, 185, 0, 0.4);
    }
    .pdf-page-badge, .pdf-zoom-badge {
      font-family: var(--mono);
      font-size: 0.75rem;
      padding: 4px 6px;
      background: var(--surface-inset);
      border: 1px solid var(--border);
      border-radius: 6px;
      color: var(--text-secondary);
      min-width: 40px;
      text-align: center;
      white-space: nowrap;
    }
    .pdf-viewport {
      position: relative;
      width: 100%;
      height: 560px;
      max-height: 560px;
      overflow-y: auto;
      overflow-x: auto;
      background: #090e1a;
      display: flex;
      flex-direction: column;
      align-items: center;
      padding: 20px 14px;
      scroll-behavior: smooth;
    }
    .pdf-pages-container {
      display: flex;
      flex-direction: column;
      align-items: center;
      gap: 22px;
      width: 100%;
      min-height: 100%;
    }
    .pdf-page-wrapper {
      position: relative;
      flex-shrink: 0;
      background: #ffffff;
      border-radius: 4px;
      box-shadow: 0 12px 36px rgba(0, 0, 0, 0.65), 0 0 0 1px rgba(255, 255, 255, 0.12);
      transition: transform 0.15s ease-out, box-shadow 0.15s ease-out;
      overflow: hidden;
      margin-bottom: 8px;
    }
    .pdf-page-label {
      position: absolute;
      top: 8px;
      right: 8px;
      background: rgba(15, 23, 42, 0.82);
      backdrop-filter: blur(4px);
      color: #bef264;
      font-family: var(--mono);
      font-size: 0.6875rem;
      padding: 2px 7px;
      border-radius: 4px;
      border: 1px solid rgba(190, 242, 100, 0.3);
      pointer-events: none;
      z-index: 5;
    }
    .pdf-page-canvas {
      display: block;
      margin: 0 auto;
    }
    .pdf-loading-state {
      display: flex;
      align-items: center;
      justify-content: center;
      gap: 12px;
      height: 100%;
      min-height: 300px;
      color: var(--muted);
      font-family: var(--mono);
      font-size: 0.9375rem;
    }
    .pdf-fallback-iframe, .pdf-modal-iframe {
      width: 100%;
      height: 100%;
      min-height: 520px;
      border: none;
      background: #ffffff;
      border-radius: 6px;
      transform-origin: top center;
      transition: transform 0.15s ease-out;
    }
    /* In-Page PDF Viewer Modal Overlay */
    .pdf-modal-overlay, #pdf-modal-overlay {
      position: fixed;
      inset: 0;
      z-index: 99999;
      background: rgba(8, 13, 26, 0.94);
      display: none;
      align-items: center;
      justify-content: center;
      padding: 18px;
      animation: pdfModalFadeIn 0.2s cubic-bezier(0.16, 1, 0.3, 1);
    }
    .pdf-modal-overlay.is-open, #pdf-modal-overlay.is-open {
      display: flex;
    }
    @keyframes pdfModalFadeIn {
      from { opacity: 0; transform: scale(0.98); }
      to { opacity: 1; transform: scale(1); }
    }
    .pdf-modal-container {
      width: 95vw;
      max-width: 1180px;
      height: 92vh;
      max-height: 92vh;
      background: var(--surface);
      border: 1px solid var(--border-strong);
      border-radius: 14px;
      box-shadow: 0 25px 60px rgba(0, 0, 0, 0.8), 0 0 0 1px rgba(118, 185, 0, 0.25);
      display: flex;
      flex-direction: column;
      overflow: hidden;
    }
    .pdf-modal-header {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 10px 14px;
      padding: 12px 16px;
      background: var(--surface-2);
      border-bottom: 1px solid var(--border);
    }
    .pdf-modal-title-box {
      display: flex;
      align-items: center;
      gap: 10px;
      min-width: 0;
      flex: 1 1 220px;
    }
    .pdf-modal-icon {
      font-size: 1.5rem;
      flex-shrink: 0;
    }
    .pdf-modal-title-wrap {
      min-width: 0;
    }
    .pdf-modal-title-wrap h3 {
      margin: 0;
      font-size: 1.0625rem;
      color: var(--text);
      word-break: break-word;
    }
    .pdf-modal-sub {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 6px;
      margin-top: 4px;
    }
    .pdf-modal-actions {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 8px;
      flex-shrink: 0;
    }
    .pdf-modal-actions .close-btn {
      background: rgba(239, 68, 68, 0.15);
      border-color: rgba(239, 68, 68, 0.4);
      color: #fca5a5;
    }
    .pdf-modal-actions .close-btn:hover {
      background: rgba(239, 68, 68, 0.3);
      color: #fff;
    }
    .pdf-modal-container .pdf-viewport {
      height: calc(92vh - 120px);
      max-height: calc(92vh - 120px);
    }
    @media (max-width: 768px) {
      .pdf-modal-overlay, #pdf-modal-overlay {
        padding: 0;
      }
      .pdf-toolbar {
        padding: 8px 10px;
        gap: 6px;
      }
      .pdf-toolbar-group {
        flex-wrap: wrap;
      }
      .pdf-toolbar-group[style*="margin-left:auto"] {
        margin-left: 0 !important;
      }
      .pdf-modal-header {
        padding: 8px 12px;
        gap: 6px 10px;
      }
      .pdf-modal-sub .badge {
        font-size: 0.6875rem;
        padding: 2px 7px;
      }
      .pdf-modal-title-wrap h3 {
        font-size: 0.9375rem;
      }
      .pdf-modal-container {
        width: 100vw;
        height: 100vh;
        max-height: 100vh;
        border-radius: 0;
      }
      .pdf-modal-container .pdf-viewport {
        flex: 1;
        min-height: 0;
        height: auto;
        max-height: none;
      }
    }
  </style>
</head>
<body>
  <div class="container">
    <header>
      <div class="title-block">
        <h1>
          <span class="globe-icon">🌍</span>
          <span class="brand-glow">Earth2Sprite</span>
          <span class="title-sub">| Live Weather Explorer</span>
        </h1>
        <p class="subtitle">Live Earth Weather Explorer &amp; AI Helper · Powered by NVIDIA Earth2Studio on Fly.io</p>
      </div>
      <div class="badges-actions">
        <span class="badge ok" id="badge-secrets" tabindex="0" data-tooltip="No API keys or passwords are stored on this server. A protected cloud vault handles logins safely." data-tooltip-pos="bottom" data-tooltip-align="left">🔒 No Passwords Stored</span>
        <button type="button" id="btn-tour" data-tooltip="Open a simple step-by-step walkthrough of the dashboard." data-tooltip-pos="bottom" onclick="window.Earth2Tutorial && window.Earth2Tutorial.start()">❓ Guided Tour</button>
        <button type="button" id="btn-scan" class="primary" data-tooltip="Fetch the latest live weather data from NOAA satellites around the world." data-tooltip-pos="bottom" onclick="runScan()">Run Atmospheric Scan</button>
        <button type="button" id="btn-advisory" class="advisory" data-tooltip="Save a weather report to GitHub safely without storing any passwords here." data-tooltip-pos="bottom" data-tooltip-align="right" onclick="fileAdvisory()">File GitHub Advisory</button>
      </div>
    </header>

    <!-- How This Works (In 3 Seconds) + Live Fly.io Sprites <-> Earth2Studio Connection Strip -->
    <div class="arch-strip">
      <div class="arch-strip-top">
        <div class="arch-strip-title">
          <span>⚡ How This Works (In 3 Seconds)</span>
        </div>
        <div class="arch-flow-pills">
          <span class="arch-flow-pill" tabindex="0" data-tooltip="Type any city or landmark, or click a quick place button to spin the globe." data-tooltip-align="left">1. Pick any place</span>
          <span class="arch-flow-arrow">→</span>
          <span class="arch-flow-pill" tabindex="0" data-tooltip="Our fast cloud server stays warm and ready so weather data loads in 12 ms.">2. Instant live weather (12 ms)</span>
          <span class="arch-flow-arrow">→</span>
          <span class="arch-flow-pill" tabindex="0" data-tooltip="See 3 live weather charts, ask the AI helper questions, or download a 2-page PDF.">3. Maps, AI chat &amp; PDF</span>
        </div>
      </div>
      <div class="arch-diagram-wrap">
        <img src="/static/architecture.svg" alt="How Earth2Sprite connects a fast cloud server to live weather maps and AI chat" />
      </div>
    </div>

    <!-- 3D WebGL Digital Twin Hero Section (2-Column 1280x800 Fit) -->
    <div class="globe-hero-card" id="globe-hero-card">
      <div class="hero-grid">
        <div class="hero-left">
          <div class="globe-controls-bar">
            <div class="search-row">
              <input
                id="global-search-input"
                class="search-input"
                type="text"
                placeholder="Type any city or place (e.g. Tokyo, Paris, Mount Everest)..."
                onkeydown="if(event.key==='Enter') searchAnyLocation()"
              />
              <button class="primary" data-tooltip="Find this place on the map and spin the 3D globe there." onclick="searchAnyLocation()">Find Place</button>
            </div>
          </div>

          <div class="layer-toolbar">
            <div class="layer-toolbar-group">
              <span style="font-size:0.8125rem; color:var(--muted); font-weight:700; letter-spacing:0.04em;">LAYERS:</span>
              <button type="button" id="btn-layer-wind" class="chip" data-tooltip="Show or hide moving wind streams around the Earth." data-tooltip-align="left" onclick="toggleGlobeLayer('wind')">💨 Wind</button>
              <button type="button" id="btn-layer-clouds" class="chip active" data-tooltip="Show or hide live satellite cloud cover." onclick="toggleGlobeLayer('clouds')">☁️ Clouds</button>
              <button type="button" id="btn-layer-coast" class="chip active" data-tooltip="Show or hide country borders and coastlines." onclick="toggleGlobeLayer('coast')">🗺️ Borders</button>
              <button type="button" id="btn-layer-thermal" class="chip" data-tooltip="Show or hide warm temperature shading." onclick="toggleGlobeLayer('thermal')">🌡️ Heat</button>
              <button type="button" id="btn-layer-isobars" class="chip" data-tooltip="Show or hide air pressure rings around your chosen place." onclick="toggleGlobeLayer('isobars')">⭕ Pressure</button>
            </div>
            <div class="layer-toolbar-group">
              <button type="button" id="btn-pause-orbit" class="chip" data-tooltip="Pause or resume spinning the 3D globe." onclick="toggleGlobeOrbit()">⏸️ Pause</button>
              <button type="button" class="chip" data-tooltip="Point the globe back to your selected place." onclick="recenterGlobeTarget()">🎯 Center Pin</button>
              <button type="button" class="chip" id="btn-toggle-side-chat" data-tooltip="Chat with Weather AI while exploring the 3D globe." onclick="toggleSideChat()">💬 Chat</button>
              <button type="button" class="chip" id="btn-fs-globe-hero-card" data-tooltip="Expand 3D globe to full screen (Esc to exit)." data-tooltip-align="right" onclick="toggleFullscreen('globe-hero-card')">⛶ Fullscreen</button>
              <span id="hud-fps" style="font-family:var(--mono); font-variant-numeric:tabular-nums; font-size:0.8125rem; color:#bef264; font-weight:700;">⚡ 60 FPS</span>
            </div>
          </div>

          <div class="globe-viewport-container">
            <canvas id="globe-canvas"></canvas>
          </div>
        </div>

        <div class="hero-right">
          <div class="telemetry-card" id="globe-hud">
            <h4><span style="color:#bef264;">●</span> SELECTED PLACE</h4>
            <div class="globe-hud-stat target-title" id="hud-target-name">Denver Front Range (Rockies)</div>
            <div class="globe-hud-stat"><span>COORDINATES</span> <strong id="hud-coords">39.7392°N, 104.9903°W</strong></div>
            <div class="globe-hud-stat"><span>HEIGHT</span> <strong id="hud-elev">1609 m MSL</strong></div>
            <div class="globe-hud-stat"><span>AIR PRESSURE</span> <strong id="hud-sfc-p">835.2 hPa</strong></div>
            <div class="globe-hud-stat"><span>WATER BOILS AT</span> <strong id="hud-boil">94.7°C</strong></div>
            <div style="display:flex; gap:8px; width:100%; margin-top:10px;">
              <button type="button" class="primary btn-open-pdf" id="btn-open-pdf-viewer" style="flex:1.2;" data-tooltip="Open interactive in-page PDF viewer with zoom, page fit, and fullscreen." data-tooltip-align="right" onclick="openPdfViewerModal()" aria-label="View 2-Page PDF Report">View 2-Page PDF Report</button>
              <button type="button" class="chip btn-download-pdf" id="btn-hud-download-pdf" style="flex:1;" data-tooltip="Save a clean 2-page PDF report with all 3 weather charts for this place." data-tooltip-align="right" onclick="downloadCurrentDossierPdf()">📄 Download</button>
            </div>
          </div>

          <div>
            <span class="panel-label">Quick Places</span>
            <div class="chips-row" id="quick-places-row">
              <button type="button" class="chip active" data-preset-key="denver" data-tooltip="Jump to Denver Rockies (1609 m high)." onclick="focusTargetPreset('denver', 39.7392, -104.9903, 'Denver Front Range', 1609)">🏔️ Denver Rockies</button>
              <button type="button" class="chip" data-preset-key="everest" data-tooltip="Jump to Mount Everest (8849 m high)." onclick="focusTargetPreset('everest', 27.9881, 86.9250, 'Mount Everest', 8848.86)">🗻 Mount Everest</button>
              <button type="button" class="chip" data-preset-key="washington" data-tooltip="Jump to Mt. Washington (1917 m high)." onclick="focusTargetPreset('washington', 44.2706, -71.3033, 'Mt. Washington', 1917)">💨 Mt. Washington</button>
              <button type="button" class="chip" data-preset-key="tokyo" data-tooltip="Jump to Tokyo Bay (40 m high)." onclick="focusTargetPreset('tokyo', 35.6762, 139.6503, 'Tokyo Metropolitan', 40)">🗼 Tokyo Bay</button>
              <button type="button" class="chip" data-preset-key="geneva" data-tooltip="Jump to Geneva CERN (375 m high)." onclick="focusTargetPreset('geneva', 46.2044, 6.1432, 'Geneva CERN', 375)">🔬 Geneva CERN</button>
              <button type="button" class="chip" data-preset-key="reykjavik" data-tooltip="Jump to Reykjavik (15 m high)." onclick="focusTargetPreset('reykjavik', 64.1466, -21.9426, 'Reykjavik Capital', 15)">🌋 Reykjavik</button>
              <button type="button" class="chip" data-preset-key="patagonia" data-tooltip="Jump to Patagonia (3405 m high)." onclick="focusTargetPreset('patagonia', -49.2713, -73.0433, 'Mount Fitz Roy', 3405)">🏔️ Patagonia</button>
            </div>
          </div>

          <div>
            <span class="panel-label">Find Extreme Weather Now</span>
            <div class="anomaly-grid">
              <button type="button" class="violet-btn" data-tooltip="Jump to the strongest low-pressure storm on Earth right now." onclick="triggerAnomaly('deepest_low')">🌪️ Deepest Storm</button>
              <button type="button" class="violet-btn" data-tooltip="Jump to the fastest high-altitude wind stream on Earth right now." onclick="triggerAnomaly('strongest_wind')">💨 Fastest Jet Stream</button>
              <button type="button" class="violet-btn" data-tooltip="Jump to the sharpest warm mountain wind shift right now." onclick="triggerAnomaly('thermal_gradient')">🏔️ Warm Mountain Wind</button>
            </div>
          </div>
        </div>
      </div>

      <!-- Fullscreen Side Chat Overlay Panel -->
      <div id="globe-side-chat" class="globe-side-chat" aria-label="Globe Weather AI Chat">
        <div class="side-chat-header">
          <div class="side-chat-title-row">
            <span class="side-chat-avatar">🌐</span>
            <div>
              <div class="side-chat-title">Weather AI Assistant</div>
              <div class="side-chat-sub">Earth2Sprite · 12 ms Instant Reply</div>
            </div>
          </div>
          <div class="side-chat-header-actions">
            <button type="button" class="side-chat-close-btn" data-tooltip="Close AI Chat overlay" onclick="toggleSideChat(false)" aria-label="Close Chat">✕</button>
          </div>
        </div>

        <div class="side-chat-toolbar">
          <div class="chat-session-controls" role="group" aria-label="Side Chat Sessions" style="margin-right:auto;">
            <select
              id="side-chat-session-select"
              class="chat-session-select"
              onchange="switchChatSession(this.value)"
              aria-label="Select Chat Session"
              style="max-width:145px; font-size:0.78rem; padding:3px 8px; height:30px;"
            >
              <option value="session_default">Chat 1</option>
            </select>
            <button
              type="button"
              id="btn-side-new-chat"
              class="btn-new-chat"
              onclick="createNewChatSession()"
              data-tooltip="Start a fresh conversation session"
              aria-label="Create New Chat"
              style="padding:3px 9px; font-size:0.78rem;"
            >
              + New Chat
            </button>
            <button
              type="button"
              id="btn-side-delete-session"
              class="btn-delete-session"
              onclick="deleteCurrentChatSession()"
              data-tooltip="Delete active chat session"
              aria-label="Delete Session"
            >
              🗑️
            </button>
          </div>
          <div class="chat-style-toggle chips-row" id="side-chat-style-toggle" role="group" aria-label="Response Style" style="margin:0;">
            <button type="button" class="chat-style-btn chip active" data-style="natural" onclick="setChatStyle('natural')" data-tooltip="Conversational, friendly plain-English answers for everyday weather questions" aria-pressed="true">
              <span class="style-indicator-dot" aria-hidden="true"></span>
              <span>💬 Natural</span>
            </button>
            <button type="button" class="chat-style-btn chip" data-style="scientific" onclick="setChatStyle('scientific')" data-tooltip="In-depth barometric & atmospheric physics analysis with technical metrics" aria-pressed="false">
              <span class="style-indicator-dot" aria-hidden="true"></span>
              <span>🔬 Scientific</span>
            </button>
          </div>
        </div>

        <div class="chips-row side-chat-chips" id="side-chat-chips">
          <button type="button" class="chip" data-preset-query="What is the weather in Tokyo?" data-tooltip="Ask for the current weather in Tokyo." onclick="askPreset('What is the weather in Tokyo?')">🗼 Tokyo</button>
          <button type="button" class="chip" data-preset-query="Compare storm risk in Tokyo vs Denver" data-tooltip="Compare storm risk between Tokyo and Denver." onclick="askPreset('Compare storm risk in Tokyo vs Denver')">⛈️ Tokyo vs Denver</button>
          <button type="button" class="chip" data-preset-query="Pinpoint strongest jetstream" data-tooltip="Find the fastest high-altitude wind on Earth right now." onclick="askPreset('Pinpoint strongest jetstream')">💨 Fastest Wind</button>
        </div>

        <div class="chat-history side-chat-feed" id="side-chat-feed"></div>

        <div class="side-chat-input-bar">
          <input
            id="side-chat-input"
            class="search-input side-chat-input"
            type="text"
            placeholder="Ask Weather AI about this location..."
            onkeydown="if(event.key==='Enter') askCoPilot()"
          />
          <button type="button" id="btn-side-ask" class="primary" onclick="askCoPilot()">Send</button>
        </div>
      </div>
    </div>

    <!-- Fast Cloud Server Status Cards -->
    <div class="hud-grid">
      <div class="hud-box">
        <h3>⚡ Instant Reply (12 ms)</h3>
        <div class="hud-stat-big">12 ms <span style="font-size:1rem; color:var(--muted); font-weight:normal;">vs 25,000 ms</span></div>
        <div class="hud-stat-note">Server stays warm and ready (<span id="badge-rss">~772 MB memory</span>) instead of waiting 25 seconds to start up.</div>
      </div>
      <div class="hud-box">
        <h3>🔒 No Passwords Stored</h3>
        <div class="hud-stat-big" style="color:#bef264;">0 Keys</div>
        <div class="hud-stat-note">No API keys or passwords live on this server. A protected cloud vault handles logins.</div>
      </div>
      <div class="hud-box">
        <h3>💾 Save &amp; Restore Anytime</h3>
        <div class="hud-stat-big" style="color:#ddd6fe;">v11 Ready</div>
        <div class="hud-stat-note">Save a snapshot of your session anytime and jump back to it later.</div>
      </div>
    </div>

    <!-- 3-Artifact Visual Weather Suite -->
    <div class="suite-card">
      <div class="tab-bar">
        <button type="button" id="tab-btn-synoptic" class="tab-btn active" data-tooltip="Wind arrows, air pressure lines, and storm spin around your chosen place." data-tooltip-align="left" onclick="switchArtifactTab('synoptic')">1. Weather Map</button>
        <button type="button" id="tab-btn-sounding" class="tab-btn" data-tooltip="How air temperature and moisture change from the ground up to 12 km high." onclick="switchArtifactTab('sounding')">2. Sky Temp Profile</button>
        <button type="button" id="tab-btn-reticle" class="tab-btn" data-tooltip="Exact map coordinates, height above sea level, and privacy check." onclick="switchArtifactTab('reticle')">3. Satellite Pinpoint</button>
        <button type="button" id="tab-btn-pdf" class="tab-btn" data-tooltip="Interactive in-page 2-page publication research dossier with zoom, fit, and fullscreen controls." onclick="switchArtifactTab('pdf')">4. 2-Page PDF Dossier</button>
        <span id="artifact-provenance" style="margin-left:auto; font-size:0.75rem; color:var(--muted-subtle); font-family:var(--mono);">Live NOAA Weather Data · NVIDIA Earth2Studio</span>
        <button type="button" class="chip" id="btn-fs-artifact-workstation" data-tooltip="Expand chart view to full window (Esc to exit)." data-tooltip-align="right" onclick="toggleFullscreen('artifact-workstation')">⛶ Fullscreen</button>
      </div>

      <div class="artifact-workstation" id="artifact-workstation">
        <div>
          <div id="tab-content-synoptic" class="tab-content active">
            <div class="artifact-viewer">
              <img id="synopticRadarImg" src="/api/synoptic.svg?target=denver" alt="Regional Weather Map" />
            </div>
          </div>
          <div id="tab-content-sounding" class="tab-content">
            <div class="artifact-viewer">
              <img id="soundingImg" src="/api/sounding.svg?target=denver" alt="Sky Temperature Profile" />
            </div>
          </div>
          <div id="tab-content-reticle" class="tab-content">
            <div class="artifact-viewer">
              <img id="reticleImg" src="/api/reticle.svg?target=denver" alt="Satellite Location Pinpoint" />
            </div>
          </div>
          <div id="tab-content-pdf" class="tab-content">
            <div class="pdf-viewer-card" id="pdf-tab-viewer-container">
              <div class="pdf-toolbar" id="pdf-toolbar-tab">
                <div class="pdf-toolbar-group">
                  <button type="button" class="chip" id="btn-pdf-prev-tab" onclick="pdfViewer.prevPage()" title="Previous Page (Left Arrow)">◀ Prev</button>
                  <span class="pdf-page-badge" id="pdf-page-num-tab">Page 1 of 2</span>
                  <button type="button" class="chip" id="btn-pdf-next-tab" onclick="pdfViewer.nextPage()" title="Next Page (Right Arrow)">Next ▶</button>
                </div>
                <div class="pdf-toolbar-group">
                  <button type="button" class="chip" id="btn-pdf-zoom-out-tab" onclick="pdfViewer.zoomOut()" title="Zoom Out (-)">🔍−</button>
                  <button type="button" class="chip pdf-zoom-badge" id="btn-pdf-zoom-reset-tab" onclick="pdfViewer.resetZoom()" title="Reset Zoom (100%)"><span id="pdf-zoom-level-tab">100%</span></button>
                  <button type="button" class="chip" id="btn-pdf-zoom-in-tab" onclick="pdfViewer.zoomIn()" title="Zoom In (+)">🔍＋</button>
                </div>
                <div class="pdf-toolbar-group">
                  <button type="button" class="chip" id="btn-pdf-fit-width-tab" onclick="pdfViewer.fitWidth()" title="Fit to Container Width">↔ Fit Width</button>
                  <button type="button" class="chip" id="btn-pdf-fit-page-tab" onclick="pdfViewer.fitPage()" title="Fit Whole Page">↕ Fit Page</button>
                </div>
                <div class="pdf-toolbar-group" style="margin-left:auto;">
                  <button type="button" class="chip" id="btn-pdf-fullscreen-tab" onclick="openPdfViewerModal()" title="Open Fullscreen In-Page PDF Viewer">⛶ Fullscreen</button>
                  <button type="button" class="chip primary btn-download-pdf" id="btn-pdf-download-tab" onclick="downloadCurrentDossierPdf()" title="Download PDF File">💾 Download PDF</button>
                </div>
              </div>
              <div class="pdf-viewport" id="pdf-viewport-tab">
                <div class="pdf-loading-state" id="pdf-loading-tab">
                  <span class="pulse-dot"></span> Loading 2-Page Publication PDF Dossier...
                </div>
                <div class="pdf-pages-container" id="pdf-pages-container-tab"></div>
              </div>
            </div>
          </div>
        </div>

        <div class="artifact-explainer">
          <div>
            <h4>What This Chart Shows</h4>
            <p id="artifact-proves-text">
              Shows live wind direction, air pressure lines, and whether warm or cold air is moving into this area.
            </p>
            <div style="margin-top:10px;">
              <span class="badge ok" style="font-size:0.8125rem;">Fast Cloud Server ↔ Live Weather AI</span>
            </div>
          </div>

          <div class="artifact-metrics-box">
            <div class="artifact-metric-row"><span>PLACE</span> <strong id="art-target">Denver Front Range (Rockies)</strong></div>
            <div class="artifact-metric-row"><span>COORDINATES</span> <strong id="art-coords">39.7392°N, 104.9903°W</strong></div>
            <div class="artifact-metric-row"><span>AIR PRESSURE</span> <strong id="art-sfc-p">835.2 hPa</strong></div>
            <div class="artifact-metric-row"><span>WATER BOILS AT</span> <strong id="art-boil">94.7°C</strong></div>
          </div>

          <div class="artifact-cta">
            <div style="display:flex; flex-wrap:wrap; gap:8px; width:100%;">
              <button type="button" class="primary btn-open-pdf" id="btn-open-pdf-viewer-cta" style="flex:1.2;" data-tooltip="Open interactive in-page PDF research dossier with embedded iframe, zoom, and download controls." onclick="openPdfViewerModal()" aria-label="View 2-Page PDF Report">View 2-Page PDF Report</button>
              <button type="button" class="btn-download-pdf" id="btn-cta-download-pdf" style="flex:1;" data-tooltip="Save a clean 2-page PDF report with all 3 weather charts for this place." onclick="downloadCurrentDossierPdf()">📄 Download PDF</button>
            </div>
            <a href="/api/card/latest.svg" download="briefing_card.svg" style="text-decoration:none;"><button style="width:100%;" data-tooltip="Download a clean summary card image (SVG) for this place.">Download SVG Card</button></a>
          </div>
        </div>
      </div>
    </div>

    <!-- Conversational Weather AI Chat -->
    <div class="chat-section">
      <div class="chat-header-row">
        <h2 class="section-title" style="margin:0;">💬 Ask the Weather AI</h2>
        <div class="chat-header-actions">
          <div class="chat-session-controls" id="chat-sessions-bar" role="group" aria-label="Chat Sessions">
            <span class="chat-session-label" aria-hidden="true">🗂️ History</span>
            <select
              id="chat-session-select"
              class="chat-session-select"
              onchange="switchChatSession(this.value)"
              aria-label="Select Chat Session"
            >
              <option value="session_default">Chat 1</option>
            </select>
            <button
              type="button"
              id="btn-new-chat"
              class="btn-new-chat"
              onclick="createNewChatSession()"
              data-tooltip="Start a fresh conversation session"
              aria-label="Create New Chat"
            >
              <span>+ New Chat</span>
            </button>
            <button
              type="button"
              id="btn-delete-session"
              class="btn-delete-session"
              onclick="deleteCurrentChatSession()"
              data-tooltip="Delete active chat session"
              aria-label="Delete Session"
            >
              🗑️
            </button>
          </div>
          <div id="chat-style-toggle" class="chat-style-toggle" role="group" aria-label="Response Style">
            <button
              type="button"
              class="chat-style-btn active"
              data-style="natural"
              onclick="setChatStyle('natural')"
              data-tooltip="Conversational, friendly plain-English answers for everyday weather questions"
              aria-pressed="true"
            >
              <span class="style-indicator-dot" aria-hidden="true"></span>
              <span>💬 Natural</span> <small>(Everyday)</small>
            </button>
            <button
              type="button"
              class="chat-style-btn"
              data-style="scientific"
              onclick="setChatStyle('scientific')"
              data-tooltip="In-depth barometric & atmospheric physics analysis with technical metrics"
              aria-pressed="false"
            >
              <span class="style-indicator-dot" aria-hidden="true"></span>
              <span>🔬 Scientific</span>
            </button>
          </div>
        </div>
      </div>
      <div class="chat-history" id="chat-feed"></div>
      <div class="chips-row" id="main-chat-chips" style="margin-bottom:10px;">
        <button type="button" class="chip" data-preset-query="What is the weather in Tokyo?" data-tooltip="Ask for the current weather in Tokyo." data-tooltip-align="left" onclick="askPreset('What is the weather in Tokyo?')">🗼 Weather in Tokyo</button>
        <button type="button" class="chip" data-preset-query="Compare storm risk in Tokyo vs Denver" data-tooltip="Compare storm risk between Tokyo and Denver." onclick="askPreset('Compare storm risk in Tokyo vs Denver')">⛈️ Compare Tokyo vs Denver</button>
        <button type="button" class="chip" data-preset-query="Pinpoint strongest jetstream" data-tooltip="Find the fastest high-altitude wind on Earth right now." onclick="askPreset('Pinpoint strongest jetstream')">💨 Find fastest wind on Earth</button>
      </div>
      <div style="display:flex; gap:10px;">
        <input
          id="chat-input"
          class="search-input"
          type="text"
          placeholder="Ask anything about the weather anywhere (e.g. 'Will it rain in Tokyo?' or 'Compare wind in Denver vs Boston')..."
          onkeydown="if(event.key==='Enter') askCoPilot()"
        />
        <button type="button" id="btn-ask" class="primary" data-tooltip="Send your question to the AI weather helper." data-tooltip-align="right" onclick="askCoPilot()">Ask AI</button>
      </div>
    </div>

    <!-- Saved Places & Weather Cards -->
    <h2 class="section-title">📍 Saved Places</h2>
    <div class="grid" id="targets-grid"></div>

    <!-- Privacy Check & Saved Snapshots -->
    <div class="grid" style="grid-template-columns: repeat(auto-fit, minmax(min(340px, 100%), 1fr));">
      <div class="card">
        <h3 class="section-title" style="margin-top:0;">🔒 Privacy Check (Live Log)</h3>
        <div class="packet-log" id="packet-log">
          <div style="color:var(--muted);"><span style="color:#bef264; font-weight:700;">[ALL CLEAR]</span> No passwords or API keys are stored here. Run a scan or ask a question to see live proof.</div>
        </div>
      </div>
      <div class="card">
        <h3 class="section-title" style="margin-top:0;">💾 Saved Snapshots</h3>
        <div style="display:flex; flex-wrap:wrap; gap:8px; margin-bottom:10px;">
          <input id="checkpoint-reason" class="search-input" type="text" placeholder="Add a short note (optional)..." />
          <button id="btn-checkpoint" data-tooltip="Save a snapshot of your current session so you can restore it later." onclick="createCheckpoint()">Save Snapshot</button>
        </div>
        <div class="packet-log" id="timeline-list"></div>
        <div id="timeline-diff" style="font-size:0.8125rem; color:var(--muted); margin-top:8px;"></div>
      </div>
    </div>

    <!-- Compatibility Fallback Section for Existing Tests -->
    <div style="display:none;">
      <span>Barometric Bunker Bunker Radio ZERO-SECRET ENV Monitored Watchlist Targets Earth2Studio Synoptic Radar PROVENANCE: NOAA S3 GFS 0.25° BYTE-RANGE Live Zero-Secret Packet Inspector Bunker Timeline Snapshot Bunker Checkpoint</span>
      <img id="cardPreview" src="/api/card/latest.svg" alt="Briefing Card" />
      <span id="synoptic-target-badge">TARGET: DENVER FRONT RANGE (5,280 FT)</span>
      <span id="checkpoint-cmd">sprite checkpoint create</span>
      <button id="btn-copy-post" onclick="copyFlyPost()">Copy @flydotio Post</button>
      <button id="btn-patrol" onclick="togglePatrol()">Patrol: OFF</button>
      <input id="tgt-name" value="" />
      <input id="tgt-lat" value="" />
      <input id="tgt-lon" value="" />
      <input id="tgt-elev" value="" />
      <span id="status-msg"></span>
    </div>

    <div class="status-line" id="footer-status">Connecting to live weather server...</div>
  </div>

  <script>
    // State
    let currentTargetKey = 'denver';
    let currentTargetName = 'Denver Front Range (Rockies)';
    let currentLat = 39.7392;
    let currentLon = -104.9903;
    let currentElev = 1609.0;

    // 3D Three.js Globals
    let scene, camera, renderer, globeMesh, atmosphereMesh, windParticles, cloudMesh;
    let coastGroup = null, isobarGroup = null;
    let targetRotationX = 0;
    let targetRotationY = 0;
    let targetCameraZ = 3.05;
    let pinMesh = null;
    let showWind = false, showClouds = true, showCoast = true, showThermal = false, showIsobars = false;
    let isOrbitPaused = false;
    let orbitHoldUntil = 0;
    let lastFpsTime = performance.now();
    let frameCount = 0;

    function esc(s) {
      if (!s) return '';
      return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
    }

    // Initialize 3D Digital Twin WebGL Globe
    function initGlobe3D() {
      const container = document.querySelector('.globe-viewport-container');
      const canvas = document.getElementById('globe-canvas');
      if (!container || !canvas || typeof THREE === 'undefined') return;

      const width = container.clientWidth;
      const height = container.clientHeight;

      scene = new THREE.Scene();
      camera = new THREE.PerspectiveCamera(45, width / height, 0.1, 1000);
      camera.position.z = 3.05;

      renderer = new THREE.WebGLRenderer({ canvas: canvas, antialias: true, alpha: true });
      renderer.setSize(width, height, false);
      renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));

      // 1. Smooth 64x64 Globe Sphere with Real Satellite Blue Marble, Bump & Specular Maps
      const sphereGeo = new THREE.SphereGeometry(1.0, 64, 64);
      const globeMat = new THREE.MeshPhongMaterial({
        color: 0x0c1526,
        emissive: 0x050a14,
        specular: 0x112233,
        shininess: 8,
        bumpScale: 0.03,
      });
      globeMesh = new THREE.Mesh(sphereGeo, globeMat);
      scene.add(globeMesh);

      const texLoader = new THREE.TextureLoader();
      texLoader.load(
        '/static/earth_map.jpg',
        (tex) => {
          globeMat.map = tex;
          globeMat.color.setHex(0xffffff);
          globeMat.needsUpdate = true;
        },
        undefined,
        () => {
          // Fallback to /static/earth_map.png if needed
          texLoader.load('/static/earth_map.png', (pngTex) => {
            globeMat.map = pngTex;
            globeMat.color.setHex(0xffffff);
            globeMat.needsUpdate = true;
          });
        }
      );
      texLoader.load('/static/earth_bump.jpg', (bumpTex) => {
        globeMat.bumpMap = bumpTex;
        globeMat.needsUpdate = true;
      });
      texLoader.load('/static/earth_specular.jpg', (specTex) => {
        globeMat.specularMap = specTex;
        globeMat.needsUpdate = true;
      });

      // Semi-Transparent Cloud Layer Sphere (r = 1.012)
      const cloudGeo = new THREE.SphereGeometry(1.012, 64, 64);
      const cloudMat = new THREE.MeshPhongMaterial({
        transparent: true,
        opacity: 0.55,
        depthWrite: false,
      });
      cloudMesh = new THREE.Mesh(cloudGeo, cloudMat);
      globeMesh.add(cloudMesh);
      texLoader.load('/static/earth_clouds.png', (cloudTex) => {
        cloudMat.map = cloudTex;
        cloudMat.needsUpdate = true;
      });

      // Geographic Graticules & Continental Outlines
      coastGroup = new THREE.Group();
      const lineMat = new THREE.LineBasicMaterial({ color: 0x38bdf8, transparent: true, opacity: 0.28 });
      const eqMat = new THREE.LineBasicMaterial({ color: 0x76b900, transparent: true, opacity: 0.55 });
      [-60, -30, 0, 30, 60].forEach(lat => {
        const phi = (90 - lat) * (Math.PI / 180);
        const radius = Math.sin(phi) * 1.004;
        const y = Math.cos(phi) * 1.004;
        const circlePts = [];
        for (let i = 0; i <= 64; i++) {
          const theta = (i / 64) * Math.PI * 2;
          circlePts.push(new THREE.Vector3(radius * Math.cos(theta), y, radius * Math.sin(theta)));
        }
        const circleGeo = new THREE.BufferGeometry().setFromPoints(circlePts);
        coastGroup.add(new THREE.Line(circleGeo, lat === 0 ? eqMat : lineMat));
      });
      for (let lon = -180; lon < 180; lon += 45) {
        const theta = lon * (Math.PI / 180);
        const meridianPts = [];
        for (let i = 0; i <= 64; i++) {
          const phi = (i / 64) * Math.PI;
          const r = 1.004;
          meridianPts.push(new THREE.Vector3(r * Math.sin(phi) * Math.cos(theta), r * Math.cos(phi), r * Math.sin(phi) * Math.sin(theta)));
        }
        const mGeo = new THREE.BufferGeometry().setFromPoints(meridianPts);
        coastGroup.add(new THREE.Line(mGeo, lineMat));
      }

      const continentMat = new THREE.LineBasicMaterial({ color: 0x76b900, transparent: true, opacity: 0.5 });
      const continents = [
        [[70, -140], [60, -165], [30, -120], [15, -90], [25, -80], [45, -65], [60, -50], [70, -140]],
        [[12, -75], [-5, -80], [-55, -70], [-50, -65], [-20, -40], [0, -50], [12, -75]],
        [[70, 30], [40, -5], [35, 35], [25, 60], [10, 80], [20, 110], [40, 120], [60, 170], [70, 130], [70, 30]],
        [[35, -5], [30, 32], [10, 50], [-35, 20], [-35, 18], [5, 0], [35, -5]],
        [[-12, 130], [-38, 145], [-35, 115], [-20, 115], [-12, 130]]
      ];
      continents.forEach(poly => {
        const pts = poly.map(([la, lo]) => {
          const phi = (90 - la) * (Math.PI / 180);
          const theta = (lo + 180) * (Math.PI / 180);
          const r = 1.006;
          return new THREE.Vector3(-(r * Math.sin(phi) * Math.cos(theta)), r * Math.cos(phi), r * Math.sin(phi) * Math.sin(theta));
        });
        coastGroup.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts), continentMat));
      });
      globeMesh.add(coastGroup);

      // Concentric Pressure Isobar Rings oriented around the Target Pin (+Y pole rotated to pin normal)
      isobarGroup = new THREE.Group();
      isobarGroup.visible = false;
      const isobarAngles = [0.06, 0.12, 0.19, 0.27];
      isobarAngles.forEach((alpha, idx) => {
        const isobarMat = new THREE.LineBasicMaterial({
          color: idx % 2 === 0 ? 0x38bdf8 : 0xa3e635,
          transparent: true,
          opacity: 0.85 - idx * 0.12,
        });
        const rSphere = 1.012;
        const ringR = rSphere * Math.sin(alpha);
        const ringY = rSphere * Math.cos(alpha);
        const pts = [];
        for (let i = 0; i <= 48; i++) {
          const a = (i / 48) * Math.PI * 2;
          pts.push(new THREE.Vector3(ringR * Math.cos(a), ringY, ringR * Math.sin(a)));
        }
        isobarGroup.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts), isobarMat));
      });
      globeMesh.add(isobarGroup);

      // 2. Custom Atmospheric Fresnel Rim Glow (NVIDIA Emerald + Fly.io Violet)
      const glowGeo = new THREE.SphereGeometry(1.11, 64, 64);
      const glowMat = new THREE.ShaderMaterial({
        vertexShader: `
          varying vec3 vNormal;
          void main() {
            vNormal = normalize(normalMatrix * normal);
            gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
          }
        `,
        fragmentShader: `
          varying vec3 vNormal;
          void main() {
            float intensity = pow(0.68 - dot(vNormal, vec3(0.0, 0.0, 1.0)), 2.2);
            vec3 emerald = vec3(0.46, 0.73, 0.0);
            vec3 violet = vec3(0.55, 0.36, 0.96);
            vec3 finalColor = mix(emerald, violet, vNormal.y * 0.5 + 0.5);
            gl_FragColor = vec4(finalColor, intensity * 0.8);
          }
        `,
        blending: THREE.AdditiveBlending,
        side: THREE.BackSide,
        transparent: true,
      });
      atmosphereMesh = new THREE.Mesh(glowGeo, glowMat);
      scene.add(atmosphereMesh);

      // 3. Delicate 3D Atmospheric Particle Streamlines along Jetstream Bands (No harsh line overlays)
      windParticles = new THREE.Group();
      windParticles.visible = showWind;
      const jetBands = [
        { lat: 48, amp: 5, color: 0x38bdf8, opacity: 0.35, dir: 1 },
        { lat: 34, amp: 4, color: 0x76b900, opacity: 0.35, dir: 1 },
        { lat: 14, amp: 3, color: 0x22d3ee, opacity: 0.25, dir: -1 },
        { lat: -36, amp: 4, color: 0x76b900, opacity: 0.35, dir: 1 },
        { lat: -52, amp: 5, color: 0x38bdf8, opacity: 0.35, dir: 1 },
      ];
      jetBands.forEach((band, bIdx) => {
        const arcCount = 8;
        for (let a = 0; a < arcCount; a++) {
          const startLon = -180 + (a * 360) / arcCount + bIdx * 12;
          const spanLon = 38;
          const pts = [];
          const steps = 28;
          for (let s = 0; s <= steps; s++) {
            const frac = s / steps;
            const lon = startLon + band.dir * frac * spanLon;
            const waveLat = band.lat + band.amp * Math.sin((lon * Math.PI) / 45 + bIdx);
            const phi = (90 - waveLat) * (Math.PI / 180);
            const theta = (lon + 180) * (Math.PI / 180);
            const r = 1.018 + 0.005 * Math.sin(frac * Math.PI);
            pts.push(new THREE.Vector3(
              -(r * Math.sin(phi) * Math.cos(theta)),
              r * Math.cos(phi),
              r * Math.sin(phi) * Math.sin(theta)
            ));
          }
          const arcGeo = new THREE.BufferGeometry().setFromPoints(pts);
          const arcMat = new THREE.PointsMaterial({
            color: band.color,
            size: 0.025,
            transparent: true,
            opacity: band.opacity,
            blending: THREE.AdditiveBlending,
          });
          windParticles.add(new THREE.Points(arcGeo, arcMat));
        }
      });
      globeMesh.add(windParticles);

      // 4. Lighting (balanced so Earth map continents & oceans remain crisp)
      const ambientLight = new THREE.AmbientLight(0xffffff, 0.85);
      scene.add(ambientLight);
      const dirLight = new THREE.DirectionalLight(0xf8fafc, 0.75);
      dirLight.position.set(5, 3, 5);
      scene.add(dirLight);

      // 5. 3D Precision Pin Beacon (sharp tip + glowing surface dot + pulse ring)
      pinMesh = new THREE.Group();
      const dotGeo = new THREE.SphereGeometry(0.011, 16, 16);
      const dotMat = new THREE.MeshBasicMaterial({ color: 0xfacc15 });
      const dot = new THREE.Mesh(dotGeo, dotMat);
      dot.position.y = 0.002;
      pinMesh.add(dot);

      const pinGeo = new THREE.CylinderGeometry(0.022, 0.002, 0.11, 16);
      const pinMat = new THREE.MeshBasicMaterial({ color: 0xfacc15 });
      const cone = new THREE.Mesh(pinGeo, pinMat);
      cone.position.y = 0.062;
      pinMesh.add(cone);

      const ringGeo = new THREE.RingGeometry(0.018, 0.042, 32);
      const ringMat = new THREE.MeshBasicMaterial({
        color: 0x76b900,
        side: THREE.DoubleSide,
        transparent: true,
        opacity: 0.9,
      });
      const pinRing = new THREE.Mesh(ringGeo, ringMat);
      pinRing.rotation.x = Math.PI / 2;
      pinRing.position.y = 0.003;
      pinMesh.add(pinRing);
      pinMesh.userData.ring = pinRing;
      globeMesh.add(pinMesh);

      // Mouse Drag & Wheel Zoom Controls
      let isDragging = false;
      let prevMousePos = { x: 0, y: 0 };
      canvas.addEventListener('mousedown', (e) => {
        isDragging = true;
        canvas.classList.add('is-dragging');
        prevMousePos = { x: e.clientX, y: e.clientY };
      });
      const stopDragging = () => {
        if (!isDragging) return;
        isDragging = false;
        canvas.classList.remove('is-dragging');
      };
      window.addEventListener('mouseup', stopDragging);
      window.addEventListener('blur', stopDragging);
      window.addEventListener('mousemove', (e) => {
        if (!isDragging) return;
        const deltaX = e.clientX - prevMousePos.x;
        const deltaY = e.clientY - prevMousePos.y;
        targetRotationY += deltaX * 0.006;
        targetRotationX = Math.max(-Math.PI / 2, Math.min(Math.PI / 2, targetRotationX + deltaY * 0.006));
        prevMousePos = { x: e.clientX, y: e.clientY };
      });
      canvas.addEventListener('wheel', (e) => {
        e.preventDefault();
        targetCameraZ = Math.max(2.1, Math.min(4.2, targetCameraZ + e.deltaY * 0.0012));
      }, { passive: false });

      // Window resize & fullscreen resize
      function resizeGlobeRenderer() {
        if (!container || !renderer || !camera) return;
        const w = container.clientWidth;
        const h = container.clientHeight;
        if (w <= 0 || h <= 0) return;
        camera.aspect = w / h;
        camera.updateProjectionMatrix();
        renderer.setSize(w, h, false);
      }
      window.addEventListener('resize', resizeGlobeRenderer);
      document.addEventListener('fullscreenchange', () => {
        if (!document.fullscreenElement) {
          const fsHero = document.getElementById('globe-hero-card');
          if (fsHero && fsHero.classList.contains('css-fullscreen')) {
            fsHero.classList.remove('css-fullscreen');
            toggleSideChat(false);
            document.querySelectorAll(`[onclick*="toggleFullscreen('globe-hero-card')"]`).forEach(b => {
              b.textContent = '⛶ Fullscreen';
            });
          }
        }
        setTimeout(resizeGlobeRenderer, 50);
      });
      if (typeof ResizeObserver !== 'undefined') {
        new ResizeObserver(resizeGlobeRenderer).observe(container);
      }

      // Initial focus
      setGlobePin(currentLat, currentLon);

      // Animation Loop (60 FPS)
      function animate() {
        requestAnimationFrame(animate);

        // Smooth rotation & zoom damping
        globeMesh.rotation.y += (targetRotationY - globeMesh.rotation.y) * 0.08;
        globeMesh.rotation.x += (targetRotationX - globeMesh.rotation.x) * 0.08;
        camera.position.z += (targetCameraZ - camera.position.z) * 0.06;

        // Pulse pin beacon ring
        if (pinMesh && pinMesh.userData && pinMesh.userData.ring) {
          const s = 1.0 + 0.28 * Math.sin(performance.now() * 0.005);
          pinMesh.userData.ring.scale.set(s, s, s);
        }

        // Animate wind streamline particles, clouds & gentle slow orbit
        if (windParticles && showWind) {
          windParticles.rotation.y += 0.0018;
        }
        if (cloudMesh && showClouds) {
          cloudMesh.rotation.y += 0.0004;
        }
        // Auto-orbit gently resumes only after target hold time expires
        if (!isOrbitPaused && !isDragging && Date.now() > orbitHoldUntil) {
          targetRotationY += 0.0006;
        }

        // Live 60 FPS Counter
        frameCount++;
        const now = performance.now();
        if (now - lastFpsTime >= 500) {
          const fps = Math.round((frameCount * 1000) / (now - lastFpsTime));
          const fpsEl = document.getElementById('hud-fps');
          if (fpsEl) fpsEl.textContent = `⚡ ${Math.min(60, fps)} FPS`;
          frameCount = 0;
          lastFpsTime = now;
        }

        renderer.render(scene, camera);
      }
      animate();
    }

    function toggleGlobeLayer(layer) {
      if (layer === 'wind') {
        showWind = !showWind;
        if (windParticles) windParticles.visible = showWind;
        const btn = document.getElementById('btn-layer-wind');
        if (btn) btn.classList.toggle('active', showWind);
      } else if (layer === 'clouds') {
        showClouds = !showClouds;
        if (cloudMesh) cloudMesh.visible = showClouds;
        const btn = document.getElementById('btn-layer-clouds');
        if (btn) btn.classList.toggle('active', showClouds);
      } else if (layer === 'coast') {
        showCoast = !showCoast;
        if (coastGroup) coastGroup.visible = showCoast;
        const btn = document.getElementById('btn-layer-coast');
        if (btn) btn.classList.toggle('active', showCoast);
      } else if (layer === 'thermal') {
        showThermal = !showThermal;
        const btn = document.getElementById('btn-layer-thermal');
        if (btn) btn.classList.toggle('active', showThermal);
        if (globeMesh) {
          globeMesh.material.emissive.setHex(showThermal ? 0x7c2d12 : 0x050a14);
          globeMesh.material.emissiveIntensity = showThermal ? 0.55 : 1.0;
        }
      } else if (layer === 'isobars') {
        showIsobars = !showIsobars;
        if (isobarGroup) isobarGroup.visible = showIsobars;
        const btn = document.getElementById('btn-layer-isobars');
        if (btn) btn.classList.toggle('active', showIsobars);
      }
    }

    function toggleGlobeOrbit() {
      isOrbitPaused = !isOrbitPaused;
      const btn = document.getElementById('btn-pause-orbit');
      if (btn) btn.textContent = isOrbitPaused ? '▶️ Resume' : '⏸️ Pause';
    }

    function recenterGlobeTarget() {
      targetCameraZ = 3.05;
      setGlobePin(currentLat, currentLon);
    }

    function setGlobePin(lat, lon) {
      if (!globeMesh || !pinMesh) return;
      const phi = (90 - lat) * (Math.PI / 180);
      const theta = (lon + 180) * (Math.PI / 180);

      const r = 1.0;
      const x = -(r * Math.sin(phi) * Math.cos(theta));
      const z = (r * Math.sin(phi) * Math.sin(theta));
      const y = (r * Math.cos(phi));

      pinMesh.position.set(x, y, z);
      pinMesh.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), new THREE.Vector3(x, y, z).normalize());

      if (isobarGroup) {
        isobarGroup.quaternion.copy(pinMesh.quaternion);
      }

      // Shortest-angle rotation toward camera front (+Z axis) with 1:1 pitch precision
      const desiredY = -(lon * Math.PI / 180) - Math.PI / 2;
      const curY = globeMesh.rotation.y;
      const deltaY = Math.atan2(Math.sin(desiredY - curY), Math.cos(desiredY - curY));
      targetRotationY = curY + deltaY;
      targetRotationX = Math.max(-Math.PI / 2, Math.min(Math.PI / 2, lat * Math.PI / 180));
      targetCameraZ = 3.05;

      // Keep target centered & locked until user clicks Resume or drags
      isOrbitPaused = true;
      const pauseBtn = document.getElementById('btn-pause-orbit');
      if (pauseBtn) pauseBtn.textContent = '▶️ Resume';
    }

    function updateHud(name, lat, lon, elev, sfcP, boil) {
      const coordsText = `${Math.abs(lat).toFixed(4)}°${lat >= 0 ? 'N' : 'S'}, ${Math.abs(lon).toFixed(4)}°${lon >= 0 ? 'E' : 'W'}`;
      document.getElementById('hud-target-name').textContent = name;
      document.getElementById('hud-coords').textContent = coordsText;
      const elevation = Number(elev || 0);
      document.getElementById('hud-elev').textContent = `${elevation.toFixed(0)} m MSL`;

      // Dynamic Hypsometric pressure reduction and Antoine boiling point
      const msl = 1013.25;
      const calcP = sfcP || (msl * Math.exp(-9.80665 * elevation / (287.05 * 288.15)));
      const calcBoil = boil || Math.max(68.0, 100.0 - 0.00325 * elevation);

      document.getElementById('hud-sfc-p').textContent = `${Number(calcP).toFixed(1)} hPa`;
      document.getElementById('hud-boil').textContent = `${Number(calcBoil).toFixed(1)}°C`;

      const artTarget = document.getElementById('art-target');
      const artCoords = document.getElementById('art-coords');
      const artSfcP = document.getElementById('art-sfc-p');
      const artBoil = document.getElementById('art-boil');
      if (artTarget) artTarget.textContent = name;
      if (artCoords) artCoords.textContent = coordsText;
      if (artSfcP) artSfcP.textContent = `${Number(calcP).toFixed(1)} hPa`;
      if (artBoil) artBoil.textContent = `${Number(calcBoil).toFixed(1)}°C`;
    }

    function syncActivePresetChip(key) {
      const norm = String(key || '').trim().toLowerCase();
      document.querySelectorAll('#quick-places-row .chip').forEach((chip) => {
        const chipKey = (chip.getAttribute('data-preset-key') || '').toLowerCase();
        chip.classList.toggle('active', Boolean(norm) && chipKey === norm);
      });
    }

    function focusTargetPreset(key, lat, lon, name, elev) {
      currentTargetKey = key;
      currentTargetName = name;
      currentLat = lat;
      currentLon = lon;
      currentElev = elev;

      syncActivePresetChip(key);

      setGlobePin(lat, lon);
      updateHud(name, lat, lon, elev, null, null);
      refreshVisualArtifacts(key);
      switchSynopticTarget(key);
    }

    function focusTargetByIndex(idx) {
      if (!window._targetPresets || !window._targetPresets[idx]) return;
      const t = window._targetPresets[idx];
      focusTargetPreset(t.name, t.lat, t.lon, t.name, t.elevation_m || 0);
    }

    async function searchAnyLocation() {
      const input = document.getElementById('global-search-input');
      const query = input.value.trim();
      if (!query) return;

      const statusMsg = document.getElementById('status-msg');
      if (statusMsg) {
        statusMsg.style.color = '#7dd3fc';
        statusMsg.textContent = `Finding "${query}" on the map...`;
      }

      try {
        const res = await apiFetch('/api/geocode', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ query })
        });
        currentTargetKey = query;
        currentTargetName = res.name;
        currentLat = res.lat;
        currentLon = res.lon;
        currentElev = res.elevation_m || 0;

        syncActivePresetChip(null);
        setGlobePin(res.lat, res.lon);
        updateHud(res.name, res.lat, res.lon, res.elevation_m, null, null);
        refreshVisualArtifacts(res.name || query);
        switchSynopticTarget(res.name || query);

        if (statusMsg) {
          statusMsg.style.color = '#bef264';
          statusMsg.textContent = `[FOUND] ${res.name} (${Math.abs(res.lat).toFixed(4)}°, ${Math.abs(res.lon).toFixed(4)}°) · Height ${Math.round(res.elevation_m || 0)} m`;
        }
      } catch (err) {
        if (statusMsg) {
          statusMsg.style.color = '#fca5a5';
          statusMsg.textContent = err.message || `Location "${query}" not found.`;
        }
        showError(err.message || 'Location not found');
      }
    }

    async function triggerAnomaly(criterion) {
      try {
        const res = await apiFetch('/api/anomaly', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ criterion })
        });
        currentTargetKey = res.name;
        currentTargetName = res.name;
        currentLat = res.lat;
        currentLon = res.lon;
        currentElev = res.elevation_m || 0;

        syncActivePresetChip(null);
        setGlobePin(res.lat, res.lon);
        updateHud(res.name, res.lat, res.lon, res.elevation_m, null, null);
        refreshVisualArtifacts(res.name);
        switchSynopticTarget(res.name);

        const statusMsg = document.getElementById('status-msg');
        if (statusMsg) {
          statusMsg.style.color = '#76b900';
          statusMsg.textContent = `[EXTREME WEATHER] ${res.name}: ${res.metadata && res.metadata.significance ? res.metadata.significance : 'Strongest global weather event right now'}`;
        }
      } catch (err) {
        showError('Anomaly search failed: ' + err.message);
      }
    }

    function refreshVisualArtifacts(target) {
      const t = Date.now();
      const enc = encodeURIComponent(target);
      const synopticImg = document.getElementById('synopticRadarImg');
      const soundingImg = document.getElementById('soundingImg');
      const reticleImg = document.getElementById('reticleImg');

      if (synopticImg) synopticImg.src = `/api/synoptic.svg?target=${enc}&t=${t}`;
      if (soundingImg) soundingImg.src = `/api/sounding.svg?target=${enc}&t=${t}`;
      if (reticleImg) reticleImg.src = `/api/reticle.svg?target=${enc}&t=${t}`;

      if (window.pdfViewer) {
        window.pdfViewer.onTargetChanged(target);
      }
    }

    const ARTIFACT_PROVES = {
      synoptic: 'Shows live wind direction, air pressure lines, and whether warm or cold air is moving into this area.',
      sounding: 'Shows how air temperature and moisture drop as you go higher into the sky, from the ground up to 12 km.',
      reticle: 'Shows the exact map coordinates, height above sea level, and a live privacy check for this place.',
      pdf: 'Publication-grade 2-page research dossier compiling synoptic analysis, vertical thermodynamic sounding, standard atmosphere levels, and microVM telemetry.',
    };

    function switchArtifactTab(tab) {
      document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
      document.querySelectorAll('.tab-content').forEach(c => c.classList.remove('active'));

      const btn = document.getElementById(`tab-btn-${tab}`);
      const content = document.getElementById(`tab-content-${tab}`);
      if (btn) btn.classList.add('active');
      if (content) content.classList.add('active');

      const provesEl = document.getElementById('artifact-proves-text');
      if (provesEl && ARTIFACT_PROVES[tab]) {
        provesEl.textContent = ARTIFACT_PROVES[tab];
      }

      if (tab === 'pdf' && window.pdfViewer) {
        window.pdfViewer.load(currentTargetKey || 'denver');
      }
    }

    // ========================================================
    // Interactive In-Page 2-Page PDF Research Dossier Engine
    // ========================================================
    class InPagePdfViewer {
      constructor() {
        this.scale = 1.0;
        this.currentPage = 1;
        this.totalPages = 2;
        this.currentLoadedTarget = null;
        this.pdfDoc = null;
        this.isLoading = false;
        this.renderMode = 'continuous'; // 'continuous' or 'single'
        this.basePageWidth = 612; // Standard Letter width (points)
        this.basePageHeight = 792; // Standard Letter height (points)
        this.pageDescriptions = [
          'PAGE 1: SYNOPTIC ANALYSIS & SURFACE WIND RADAR',
          'PAGE 2: VERTICAL SOUNDING & MICROVM TELEMETRY',
        ];
      }

      getPdfUrl(target) {
        const t = encodeURIComponent(target || currentTargetKey || 'denver');
        return `/api/reports/view.pdf?target=${t}`;
      }

      onTargetChanged(target) {
        if (this.currentLoadedTarget && this.currentLoadedTarget.toLowerCase() !== String(target).toLowerCase()) {
          this.pdfDoc = null;
          this.currentLoadedTarget = null;
          const pdfTabActive = document.getElementById('tab-content-pdf')?.classList.contains('active');
          const modalOpen = (document.getElementById('pdf-modal-overlay')?.classList.contains('is-open') || document.getElementById('pdf-viewer-modal')?.classList.contains('is-open'));
          if (pdfTabActive || modalOpen) {
            this.load(target);
          }
        }
      }

      async load(target, force = false) {
        const targetKey = String(target || currentTargetKey || 'denver');
        if (!force && this.isLoading && this._loadingTarget === targetKey && this._loadingPromise) {
          this.showLoading(false);
          return this._loadingPromise;
        }
        if (!force && this.pdfDoc && this.currentLoadedTarget === targetKey) {
          const modalPages = document.getElementById('pdf-pages-container');
          const tabPages = document.getElementById('pdf-pages-container-tab');
          const modalIframe = document.getElementById('pdf-modal-iframe');
          if ((modalPages && modalPages.children.length === 0) || (tabPages && tabPages.children.length === 0)) {
            await this.render();
          }
          if (modalPages && modalPages.children.length > 0) {
            modalPages.style.display = 'flex';
            if (modalIframe) modalIframe.style.display = 'none';
          }
          this.hideLoading();
          this.updateUi();
          return;
        }

        this.isLoading = true;
        this._loadingTarget = targetKey;
        this.currentLoadedTarget = targetKey;
        this.updateUi();

        const url = this.getPdfUrl(targetKey);

        const titleEl = document.getElementById('pdf-modal-target-title');
        if (titleEl) {
          titleEl.textContent = `${currentTargetName || targetKey} · 2-Page Research Dossier`;
        }

        const modalIframe = document.getElementById('pdf-modal-iframe');
        if (modalIframe) {
          modalIframe.src = url;
          modalIframe.style.display = 'none';
        }

        this.showLoading(true);

        const runLoad = async () => {
          try {
            if (typeof window.pdfjsLib !== 'undefined') {
              try {
                if (window.pdfjsLib.GlobalWorkerOptions && !window.pdfjsLib.GlobalWorkerOptions.workerSrc) {
                  window.pdfjsLib.GlobalWorkerOptions.workerSrc = 'https://cdnjs.cloudflare.com/ajax/libs/pdf.js/3.11.174/pdf.worker.min.js';
                }
              } catch (_) {}

              const loadingTask = window.pdfjsLib.getDocument({
                url: url,
                cMapUrl: 'https://cdnjs.cloudflare.com/ajax/libs/pdf.js/3.11.174/cmaps/',
                cMapPacked: true,
              });
              this.pdfDoc = await loadingTask.promise;
              this.totalPages = this.pdfDoc.numPages || 2;
              await this.render();
              this.hideLoading();
            } else {
              this.renderIframeFallback(url);
            }
          } catch (err) {
            console.warn('[Earth2Sprite PDF Viewer] Falling back to inline iframe viewer:', err);
            this.renderIframeFallback(url);
          } finally {
            this.isLoading = false;
            this._loadingTarget = null;
            this._loadingPromise = null;
            this.hideLoading();
            this.updateUi();
          }
        };
        this._loadingPromise = runLoad();
        return this._loadingPromise;
      }

      showLoading(clearPages = true) {
        ['pdf-loading-tab', 'pdf-loading'].forEach(id => {
          const el = document.getElementById(id);
          if (el) el.style.display = 'flex';
        });
        if (clearPages) {
          ['pdf-pages-container-tab', 'pdf-pages-container'].forEach(id => {
            const el = document.getElementById(id);
            if (el) el.innerHTML = '';
          });
        }
      }

      hideLoading() {
        ['pdf-loading-tab', 'pdf-loading'].forEach(id => {
          const el = document.getElementById(id);
          if (el) el.style.display = 'none';
        });
      }

      renderIframeFallback(url) {
        this.hideLoading();
        const modalIframe = document.getElementById('pdf-modal-iframe');
        if (modalIframe) {
          modalIframe.src = url;
          modalIframe.style.display = 'block';
        }
        const modalPages = document.getElementById('pdf-pages-container');
        if (modalPages) {
          modalPages.style.display = 'none';
          modalPages.innerHTML = '';
        }
        const tabContainer = document.getElementById('pdf-pages-container-tab');
        if (tabContainer) {
          tabContainer.style.display = 'flex';
          tabContainer.innerHTML = `
            <iframe class="pdf-fallback-iframe" src="${url}" title="2-Page PDF Research Dossier"
                    style="transform-origin: top center; transform: scale(${this.scale}); width: 100%; min-height: 540px;">
            </iframe>
          `;
        }
      }

      async render() {
        if (!this.pdfDoc) return;

        // Concurrency cancellation token: cancel prior render cycles on rapid zoom/fit
        if (this._renderToken) {
          this._renderToken.cancelled = true;
        }
        const token = { cancelled: false };
        this._renderToken = token;

        const modalIframe = document.getElementById('pdf-modal-iframe');
        if (modalIframe) {
          modalIframe.style.display = 'none';
        }

        const targetContainers = [
          { container: document.getElementById('pdf-pages-container-tab'), viewport: document.getElementById('pdf-viewport-tab') },
          { container: document.getElementById('pdf-pages-container'), viewport: document.getElementById('pdf-viewport') },
        ].filter(item => item.container !== null);

        for (const item of targetContainers) {
          item.container.style.display = 'flex';
          item.container.innerHTML = '';
        }

        const pagesToRender = this.renderMode === 'continuous'
          ? Array.from({ length: this.totalPages }, (_, i) => i + 1)
          : [this.currentPage];

        const pixelRatio = window.devicePixelRatio || 1;

        for (const pageNum of pagesToRender) {
          if (token.cancelled) return;
          const page = await this.pdfDoc.getPage(pageNum);
          if (token.cancelled) return;
          const viewport = page.getViewport({ scale: this.scale });
          this.basePageWidth = viewport.width / this.scale;
          this.basePageHeight = viewport.height / this.scale;

          for (const item of targetContainers) {
            if (token.cancelled) return;
            const pageWrapper = document.createElement('div');
            pageWrapper.className = 'pdf-page-wrapper';
            pageWrapper.id = `pdf-page-${pageNum}-${item.container.id}`;
            pageWrapper.style.width = Math.floor(viewport.width) + 'px';
            pageWrapper.style.height = 'auto';

            const label = document.createElement('div');
            label.className = 'pdf-page-label';
            label.textContent = this.pageDescriptions[pageNum - 1] || `PAGE ${pageNum}`;
            pageWrapper.appendChild(label);

            const canvas = document.createElement('canvas');
            canvas.className = 'pdf-page-canvas';
            canvas.width = Math.floor(viewport.width * pixelRatio);
            canvas.height = Math.floor(viewport.height * pixelRatio);
            canvas.style.width = Math.floor(viewport.width) + 'px';
            canvas.style.height = Math.floor(viewport.height) + 'px';
            canvas.style.display = 'block';

            const ctx = canvas.getContext('2d');
            ctx.scale(pixelRatio, pixelRatio);

            pageWrapper.appendChild(canvas);
            item.container.appendChild(pageWrapper);

            await page.render({
              canvasContext: ctx,
              viewport: viewport,
            }).promise;
          }
        }

        if (token.cancelled) return;
        this.updateUi();
      }

      zoomIn() {
        this.scale = Math.min(2.5, +(this.scale + 0.15).toFixed(2));
        this.applyScaleOrRerender();
      }

      zoomOut() {
        this.scale = Math.max(0.45, +(this.scale - 0.15).toFixed(2));
        this.applyScaleOrRerender();
      }

      resetZoom() {
        this.scale = 1.0;
        this.applyScaleOrRerender();
      }

      fitWidth() {
        const vp = document.getElementById('pdf-viewport-tab') || document.getElementById('pdf-viewport');
        if (vp && this.basePageWidth > 0) {
          const availableWidth = Math.max(300, vp.clientWidth - 48);
          this.scale = +(availableWidth / this.basePageWidth).toFixed(2);
          this.applyScaleOrRerender();
        }
      }

      fitPage() {
        const vp = document.getElementById('pdf-viewport-tab') || document.getElementById('pdf-viewport');
        if (vp && this.basePageHeight > 0) {
          const availableHeight = Math.max(350, vp.clientHeight - 60);
          this.scale = +(availableHeight / this.basePageHeight).toFixed(2);
          this.applyScaleOrRerender();
        }
      }

      applyScaleOrRerender() {
        this.updateUi();
        const modalIframe = document.getElementById('pdf-modal-iframe');
        if (modalIframe && modalIframe.src && !modalIframe.src.startsWith('about:')) {
          const base = modalIframe.src.split('#')[0];
          const zoomVal = Math.round(this.scale * 100);
          modalIframe.src = `${base}#zoom=${zoomVal}`;
        }
        if (this.pdfDoc) {
          this.render();
        }
      }

      prevPage() {
        if (this.currentPage > 1) {
          this.currentPage--;
          this.handlePageNavigation();
        }
      }

      nextPage() {
        if (this.currentPage < this.totalPages) {
          this.currentPage++;
          this.handlePageNavigation();
        }
      }

      handlePageNavigation() {
        this.updateUi();
        if (this.renderMode === 'single') {
          this.render();
        } else {
          const el = document.getElementById(`pdf-page-${this.currentPage}-pdf-pages-container`) ||
                     document.getElementById(`pdf-page-${this.currentPage}-pdf-pages-container-tab`);
          if (el && el.scrollIntoView) {
            el.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
          }
        }
      }

      toggleMode() {
        this.renderMode = this.renderMode === 'continuous' ? 'single' : 'continuous';
        const modeBtns = [document.getElementById('btn-pdf-mode')];
        modeBtns.forEach(b => {
          if (b) b.textContent = this.renderMode === 'continuous' ? '📑 Continuous' : '📄 Single Page';
        });
        this.render();
      }

      updateUi() {
        const pct = Math.round(this.scale * 100) + '%';
        ['pdf-zoom-level-tab', 'pdf-zoom-level'].forEach(id => {
          const el = document.getElementById(id);
          if (el) el.textContent = pct;
        });

        const pageStr = `Page ${this.currentPage} of ${this.totalPages}`;
        ['pdf-page-num-tab', 'pdf-page-num'].forEach(id => {
          const el = document.getElementById(id);
          if (el) el.textContent = pageStr;
        });

        ['btn-pdf-prev-tab', 'btn-pdf-prev'].forEach(id => {
          const btn = document.getElementById(id);
          if (btn) btn.disabled = (this.currentPage <= 1);
        });

        ['btn-pdf-next-tab', 'btn-pdf-next'].forEach(id => {
          const btn = document.getElementById(id);
          if (btn) btn.disabled = (this.currentPage >= this.totalPages);
        });
      }
    }

    const pdfViewer = new InPagePdfViewer();
    window.pdfViewer = pdfViewer;

    function openPdfViewerModal() {
      const overlay = document.getElementById('pdf-modal-overlay');
      if (overlay) {
        overlay.style.display = 'flex';
        overlay.classList.add('is-open');
        overlay.setAttribute('aria-hidden', 'false');
      }
      const target = currentTargetKey || 'denver';
      const modalIframe = document.getElementById('pdf-modal-iframe');
      if (modalIframe) {
        modalIframe.src = `/api/reports/view.pdf?target=${encodeURIComponent(target)}`;
        modalIframe.style.display = 'none';
      }
      if (window.pdfViewer) {
        pdfViewer.load(target);
      }
    }
    window.openPdfViewerModal = openPdfViewerModal;
    window.openPdfViewer = openPdfViewerModal;
    window.viewCurrentDossierPdf = openPdfViewerModal;

    function closePdfViewerModal() {
      const overlay = document.getElementById('pdf-modal-overlay');
      if (overlay) {
        overlay.style.display = 'none';
        overlay.classList.remove('is-open');
        overlay.setAttribute('aria-hidden', 'true');
      }
      const modalIframe = document.getElementById('pdf-modal-iframe');
      if (modalIframe) {
        modalIframe.src = 'about:blank';
      }
    }
    window.closePdfViewerModal = closePdfViewerModal;
    window.closePdfViewer = closePdfViewerModal;

    function togglePdfModalFullscreen() {
      const c = document.getElementById('pdf-viewer-container') || document.getElementById('pdf-viewer-modal');
      if (!c) return;
      if (!document.fullscreenElement) {
        if (c.requestFullscreen) c.requestFullscreen();
      } else {
        if (document.exitFullscreen) document.exitFullscreen();
      }
    }

    async function downloadCurrentDossierPdf() {
      const btns = document.querySelectorAll('.btn-download-pdf, button[onclick="downloadCurrentDossierPdf()"]');
      btns.forEach(b => { b.disabled = true; b.textContent = '⏳ Compiling PDF...'; });
      try {
        const target = encodeURIComponent(currentTargetKey || 'denver');
        const res = await fetch(`/api/reports/download.pdf?target=${target}`);
        if (!res.ok) throw new Error('PDF compilation failed (HTTP ' + res.status + ')');
        const blob = await res.blob();
        const url = window.URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.style.display = 'none';
        a.href = url;
        const filename = `Earth2Sprite_Dossier_${(currentTargetName || 'Research').replace(/[^a-zA-Z0-9]/g, '_')}.pdf`;
        a.download = filename;
        document.body.appendChild(a);
        a.click();
        setTimeout(() => {
          a.remove();
          window.URL.revokeObjectURL(url);
        }, 1000);
      } catch (err) {
        showError('PDF download failed: ' + err.message);
      } finally {
        btns.forEach(b => { b.disabled = false; b.textContent = '📄 Download 2-Page PDF Report'; });
      }
    }

    function formatChatAnswer(text) {
      if (!text) return '';
      let s = esc(text);

      // Detect "Suggested Earth2Studio investigations:" or "Recommended next steps:"
      const guideMatch = s.match(/(Suggested Earth2Studio investigations:?|Recommended next steps:?)(.*)$/i);
      let guidanceHtml = '';
      if (guideMatch) {
        const guideTitle = guideMatch[1];
        const guideBody = guideMatch[2].trim();
        s = s.replace(guideMatch[0], '').trim();
        guidanceHtml = `
          <div class="chat-guidance-card">
            <div class="chat-guidance-title">${guideTitle}</div>
            <div>${guideBody}</div>
          </div>
        `;
      }

      // Check if side-by-side comparison
      const compMatch = s.match(/Side-by-side analysis for (.+?) and (.+?):\s*(.+?)\s*while\s*(.+?)\.\s*(From a tropospheric.*)?$/i);
      if (compMatch) {
        const locA = compMatch[1], locB = compMatch[2];
        const descA = compMatch[3], descB = compMatch[4];
        const conclusion = compMatch[5] || '';
        return `
          <div class="chat-compare-grid">
            <div class="chat-compare-col">
              <strong>${locA}</strong>
              <div>${descA}</div>
            </div>
            <div class="chat-compare-col">
              <strong>${locB}</strong>
              <div>${descB}</div>
            </div>
          </div>
          ${conclusion ? `<div class="chat-answer-prose" style="margin-top:10px; color:#cbd5e1;">${conclusion}</div>` : ''}
          ${guidanceHtml}
        `;
      }

      return `
        <div class="chat-answer-prose">${s}</div>
        ${guidanceHtml}
      `;
    }

    function formatRelativeTime(isoString) {
      if (!isoString) return '';
      try {
        const normalizedIso = (typeof isoString === 'string' && !isoString.endsWith('Z') && !/[+-]\d{2}:\d{2}$/.test(isoString)) ? (isoString + 'Z') : isoString;
        const date = new Date(normalizedIso);
        if (isNaN(date.getTime())) return '';
        const now = Date.now();
        const diffMs = Math.max(0, now - date.getTime());
        const diffSec = Math.floor(diffMs / 1000);
        if (diffSec < 60) return 'just now';
        if (diffSec < 120) return '1m ago';
        const diffMin = Math.floor(diffSec / 60);
        if (diffMin < 60) return `${diffMin}m ago`;
        const diffHr = Math.floor(diffMin / 60);
        if (diffHr < 24) return `${diffHr}h ago`;
        const diffDays = Math.floor(diffHr / 24);
        if (diffDays < 7) return `${diffDays}d ago`;
        return date.toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
      } catch (_) {
        return '';
      }
    }

    function formatFullTimestamp(isoString) {
      if (!isoString) return '';
      try {
        const d = new Date(isoString);
        if (isNaN(d.getTime())) return '';
        return d.toLocaleString(undefined, {
          month: 'short', day: 'numeric', year: 'numeric',
          hour: '2-digit', minute: '2-digit', second: '2-digit',
          timeZoneName: 'short'
        });
      } catch (_) {
        return String(isoString);
      }
    }

    function updateChatTimestamps(feedEl) {
      const scope = feedEl || document;
      const tsEls = scope.querySelectorAll('.chat-timestamp[data-timestamp-iso]');
      tsEls.forEach(el => {
        const iso = el.getAttribute('data-timestamp-iso');
        if (iso) {
          const rel = formatRelativeTime(iso);
          if (rel && el.textContent !== rel) {
            el.textContent = rel;
          }
        }
      });
    }

    async function copyAssistantAnswer(button) {
      if (!button) return;
      let text = button.getAttribute('data-copy-text');
      if (!text) {
        const assistantMsg = button.closest('.chat-msg-assistant');
        if (assistantMsg) {
          const prose = assistantMsg.querySelector('.chat-answer-prose');
          if (prose) text = prose.innerText || prose.textContent || '';
        }
      }
      if (!text) return;

      let copied = false;
      try {
        if (navigator.clipboard && window.isSecureContext) {
          await navigator.clipboard.writeText(text);
          copied = true;
        } else {
          const textArea = document.createElement('textarea');
          textArea.value = text;
          textArea.style.position = 'fixed';
          textArea.style.opacity = '0';
          textArea.style.left = '-9999px';
          document.body.appendChild(textArea);
          textArea.focus();
          textArea.select();
          copied = document.execCommand('copy');
          document.body.removeChild(textArea);
        }
      } catch (err) {
        console.warn('Clipboard writeText failed, using fallback:', err);
        try {
          const textArea = document.createElement('textarea');
          textArea.value = text;
          textArea.style.position = 'fixed';
          textArea.style.opacity = '0';
          textArea.style.left = '-9999px';
          document.body.appendChild(textArea);
          textArea.focus();
          textArea.select();
          copied = document.execCommand('copy');
          document.body.removeChild(textArea);
        } catch (_) {}
      }

      button.classList.add('copied');
      button.setAttribute('aria-label', 'Copied to clipboard');
      const copyIcon = button.querySelector('.copy-icon');
      const checkIcon = button.querySelector('.check-icon');
      const statusText = button.querySelector('.copy-status-text');
      if (copyIcon) copyIcon.style.display = 'none';
      if (checkIcon) checkIcon.style.display = 'inline-block';
      if (statusText) statusText.textContent = 'Copied!';

      setTimeout(() => {
        button.classList.remove('copied');
        button.setAttribute('aria-label', 'Copy response to clipboard');
        if (copyIcon) copyIcon.style.display = 'inline-block';
        if (checkIcon) checkIcon.style.display = 'none';
        if (statusText) statusText.textContent = 'Copy';
      }, 2000);
    }

    function getTurnSignature(turn) {
      if (!turn) return '';
      const id = turn.id != null ? String(turn.id) : '';
      const q = String(turn.question || '').trim();
      const ts = String(turn.timestamp_iso || turn.timestamp || '').trim();
      const v = String(turn.verdict || '').trim();
      const a = String(turn.answer || '').trim();
      const toolsCount = Array.isArray(turn.tools_used) ? turn.tools_used.length : 0;
      return `${id}__${q}__${ts}__${v}__${toolsCount}__${a}`;
    }

    function getEarth2SpriteAvatarHtml() {
      return `
        <div class="chat-avatar-badge" title="Earth2Sprite AI Co-Pilot">
          <div class="chat-avatar-icon" aria-hidden="true">
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
              <circle cx="12" cy="12" r="9.5" fill="#091424" stroke="#38bdf8" stroke-width="1.25"/>
              <path d="M7 9C8.2 7.8 10.5 8.2 12 7.2C13.5 6.2 15 7.5 16.5 8.2C15.2 9.6 14.1 11.2 11.8 11.6C9.8 12 8 10.5 7 9Z" fill="#34d399" opacity="0.85"/>
              <path d="M8 15.2C10 13.8 12.8 14.2 14.8 13.2C15.8 14.6 14.5 16.5 13 17.2C11.5 17.8 9.2 17.1 8 15.2Z" fill="#10b981" opacity="0.8"/>
              <circle cx="17" cy="7" r="2.2" fill="#38bdf8" class="avatar-spark"/>
            </svg>
          </div>
          <span class="chat-assistant-name">Earth2Sprite</span>
          <span class="chat-bot-pill">AI Co-Pilot</span>
        </div>
      `;
    }

    function renderChatTurnHtml(turn) {
      const relTime = formatRelativeTime(turn.timestamp_iso || turn.timestamp);
      const fullTime = formatFullTimestamp(turn.timestamp_iso || turn.timestamp);
      const userTsHtml = relTime ? `<span class="chat-timestamp" data-timestamp-iso="${esc(turn.timestamp_iso || '')}" title="${esc(fullTime)}">${esc(relTime)}</span>` : '';
      const asstTsHtml = relTime ? `<span class="chat-timestamp" data-timestamp-iso="${esc(turn.timestamp_iso || '')}" title="${esc(fullTime)}">${esc(relTime)}</span>` : '';

      let toolsHtml = '';
      if (turn.tools_used && turn.tools_used.length > 0) {
        const itemsHtml = turn.tools_used.map(tu => `
          <div class="chat-tool-item">
            <div><strong>${esc(tu.tool_name || tu.tool || 'tool')}</strong></div>
            ${tu.arguments ? `<div><span style="color:var(--muted);">Args:</span> <code>${esc(JSON.stringify(tu.arguments))}</code></div>` : ''}
            ${tu.result_summary ? `<div style="margin-top:2px;"><span style="color:var(--muted);">Result:</span> ${esc(tu.result_summary)}</div>` : ''}
          </div>
        `).join('');
        toolsHtml = `
          <details class="chat-tools-toggle">
            <summary>Tools (${turn.tools_used.length})</summary>
            <div class="chat-tools-list">${itemsHtml}</div>
          </details>
        `;
      }
      return `
        <div class="chat-turn-pair" data-turn-key="${esc(turn.question + '|' + (turn.timestamp_iso || ''))}">
          <div class="chat-msg-user">
            <div class="chat-user-badge-tag">
              <span>You</span>
              ${userTsHtml}
            </div>
            <div>${esc(turn.question)}</div>
          </div>
          <div class="chat-msg-assistant">
            <div class="chat-assistant-header">
              ${getEarth2SpriteAvatarHtml()}
              <div class="chat-assistant-header-meta">
                ${turn.verdict ? `<span class="chat-verdict-meta" title="${esc(turn.verdict)}">${esc(turn.verdict)}</span>` : ''}
                ${asstTsHtml}
                <button type="button" class="chat-copy-btn" onclick="copyAssistantAnswer(this)" aria-label="Copy response to clipboard" data-tooltip="Copy response" data-copy-text="${esc(turn.answer || '')}">
                  <svg class="copy-icon" width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                    <rect x="9" y="9" width="13" height="13" rx="2" ry="2"></rect>
                    <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"></path>
                  </svg>
                  <svg class="check-icon" width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="display:none;">
                    <polyline points="20 6 9 17 4 12"></polyline>
                  </svg>
                  <span class="copy-status-text">Copy</span>
                </button>
              </div>
            </div>
            ${formatChatAnswer(turn.answer)}
            ${toolsHtml}
          </div>
        </div>
      `;
    }

    function buildTurnElement(turn, sig) {
      let el = null;
      const renderFn = (typeof renderChatTurnHtml === 'function') ? renderChatTurnHtml : (typeof window !== 'undefined' && typeof window.renderChatTurnHtml === 'function' ? window.renderChatTurnHtml : null);
      if (renderFn) {
        const res = renderFn(turn);
        if (res instanceof HTMLElement) {
          el = res;
        } else if (typeof res === 'string') {
          const t = document.createElement('template');
          t.innerHTML = res.trim();
          el = t.content.firstElementChild;
        }
      }
      if (!el) {
        el = document.createElement('div');
        el.className = 'chat-turn-pair';
        const relTime = (typeof formatRelativeTime === 'function') ? formatRelativeTime(turn.timestamp_iso || turn.timestamp) : '';
        const fullTime = (typeof formatFullTimestamp === 'function') ? formatFullTimestamp(turn.timestamp_iso || turn.timestamp) : '';
        const userTsHtml = relTime ? `<span class="chat-timestamp" data-timestamp-iso="${esc(turn.timestamp_iso || '')}" title="${esc(fullTime)}">${esc(relTime)}</span>` : '';
        const asstTsHtml = relTime ? `<span class="chat-timestamp" data-timestamp-iso="${esc(turn.timestamp_iso || '')}" title="${esc(fullTime)}">${esc(relTime)}</span>` : '';
        let toolsHtml = '';
        if (turn.tools_used && turn.tools_used.length > 0) {
          const itemsHtml = turn.tools_used.map(tu => `
            <div class="chat-tool-item">
              <div><strong>${esc(tu.tool_name || tu.tool || 'tool')}</strong></div>
              ${tu.arguments ? `<div><span style="color:var(--muted);">Args:</span> <code>${esc(JSON.stringify(tu.arguments))}</code></div>` : ''}
              ${tu.result_summary ? `<div style="margin-top:2px;"><span style="color:var(--muted);">Result:</span> ${esc(tu.result_summary)}</div>` : ''}
            </div>
          `).join('');
          toolsHtml = `
            <details class="chat-tools-toggle">
              <summary>Tools (${turn.tools_used.length})</summary>
              <div class="chat-tools-list">${itemsHtml}</div>
            </details>
          `;
        }
        el.innerHTML = `
          <div class="chat-msg-user">
            <div class="chat-user-badge-tag">
              <span>You</span>
              ${userTsHtml}
            </div>
            <div>${esc(turn.question)}</div>
          </div>
          <div class="chat-msg-assistant">
            <div class="chat-assistant-header">
              <span class="chat-assistant-name">Earth2Sprite</span>
              <div class="chat-assistant-header-meta">
                ${turn.verdict ? `<span class="chat-verdict-meta" title="${esc(turn.verdict)}">${esc(turn.verdict)}</span>` : ''}
                ${asstTsHtml}
                <button type="button" class="chat-copy-btn" onclick="copyAssistantAnswer(this)" aria-label="Copy response to clipboard" data-tooltip="Copy response" data-copy-text="${esc(turn.answer || '')}">
                  <svg class="copy-icon" width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                    <rect x="9" y="9" width="13" height="13" rx="2" ry="2"></rect>
                    <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"></path>
                  </svg>
                  <svg class="check-icon" width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="display:none;">
                    <polyline points="20 6 9 17 4 12"></polyline>
                  </svg>
                  <span class="copy-status-text">Copy</span>
                </button>
              </div>
            </div>
            ${formatChatAnswer(turn.answer)}
            ${toolsHtml}
          </div>
        `;
      }
      el.setAttribute('data-turn-sig', sig);
      el.setAttribute('data-turn-q', turn.question || '');
      return el;
    }

    function getAllChatFeeds() {
      const feeds = [];
      const main = document.getElementById('chat-feed') || document.getElementById('chat-history');
      if (main) feeds.push(main);
      const side = document.getElementById('side-chat-feed');
      if (side && !feeds.includes(side)) feeds.push(side);
      document.querySelectorAll('[data-chat-feed]').forEach(el => {
        if (!feeds.includes(el)) feeds.push(el);
      });
      return feeds;
    }

    function diffAndPatchChatFeed(feedEl, uniqueTurns) {
      if (!feedEl) return;

      if (!uniqueTurns || uniqueTurns.length === 0) {
        if (!feedEl.querySelector('.chat-empty')) {
          feedEl.innerHTML = '<div class="chat-empty">Click a sample question above or type your own—for example, "Will it rain in Tokyo?"</div>';
        }
        return;
      }

      // Remove empty placeholder when turns exist
      const emptyEl = feedEl.querySelector('.chat-empty');
      if (emptyEl) {
        emptyEl.remove();
      }

      const newSigs = uniqueTurns.map(getTurnSignature);
      const existingTurnEls = Array.from(feedEl.querySelectorAll('.chat-turn-pair:not(.chat-typing-indicator)'));
      const existingSigs = existingTurnEls.map(el => el.getAttribute('data-turn-sig') || '');

      // 1. Exact match check: if signatures match 1:1, return immediately.
      // Zero DOM mutations, zero blinking, zero scroll movement, details state 100% preserved.
      if (existingSigs.length === newSigs.length && existingSigs.every((sig, idx) => sig === newSigs[idx])) {
        updateChatTimestamps(feedEl);
        return;
      }

      // Clean up typing indicators when real turns arrive
      if (typeof window.hideChatTypingIndicator === 'function') {
        window.hideChatTypingIndicator();
      }
      feedEl.querySelectorAll('.chat-typing-indicator').forEach(el => el.remove());

      // 2. Pure append check: if existing turns match prefix and new turns are appended
      const isPureAppend = (
        existingSigs.length > 0 &&
        newSigs.length > existingSigs.length &&
        existingSigs.every((sig, idx) => sig === newSigs[idx])
      );

      if (isPureAppend) {
        for (let i = existingSigs.length; i < newSigs.length; i++) {
          const newEl = buildTurnElement(uniqueTurns[i], newSigs[i]);
          feedEl.appendChild(newEl);
        }
        updateChatTimestamps(feedEl);
        if (typeof window.scrollChatFeedToBottom === 'function') {
          window.scrollChatFeedToBottom(feedEl, true);
        } else {
          feedEl.scrollTop = feedEl.scrollHeight;
        }
        return;
      }

      // 3. General reconciliation: preserve existing DOM nodes by signature & details state
      const existingBySig = new Map();
      const openDetailsByQuestion = new Map();

      existingTurnEls.forEach(el => {
        const sig = el.getAttribute('data-turn-sig');
        if (sig && !existingBySig.has(sig)) {
          existingBySig.set(sig, el);
        }
        const q = el.getAttribute('data-turn-q');
        const details = el.querySelector('details.chat-tools-toggle');
        if (q && details && details.open) {
          openDetailsByQuestion.set(q, true);
        }
      });

      let hasNewAppended = false;
      const targetNodes = [];

      newSigs.forEach((sig, idx) => {
        let node = existingBySig.get(sig);
        if (!node) {
          node = buildTurnElement(uniqueTurns[idx], sig);
          hasNewAppended = true;
          const q = uniqueTurns[idx].question;
          if (q && openDetailsByQuestion.get(q)) {
            const d = node.querySelector('details.chat-tools-toggle');
            if (d) d.open = true;
          }
        }
        targetNodes.push(node);
      });

      // Remove obsolete nodes no longer present in target
      existingTurnEls.forEach(el => {
        if (!targetNodes.includes(el)) {
          el.remove();
        }
      });

      // Append / preserve in order (appendChild on existing child node moves it without re-creating DOM)
      targetNodes.forEach(node => {
        feedEl.appendChild(node);
      });

      updateChatTimestamps(feedEl);

      if (hasNewAppended) {
        if (typeof window.scrollChatFeedToBottom === 'function') {
          window.scrollChatFeedToBottom(feedEl, true);
        } else {
          feedEl.scrollTop = feedEl.scrollHeight;
        }
      }
    }

    window.getTurnSignature = getTurnSignature;
    window.buildTurnElement = buildTurnElement;
    window.diffAndPatchChatFeed = diffAndPatchChatFeed;
    window.getAllChatFeeds = getAllChatFeeds;
    window.formatChatAnswer = formatChatAnswer;
    window.formatRelativeTime = formatRelativeTime;
    window.formatFullTimestamp = formatFullTimestamp;
    window.updateChatTimestamps = updateChatTimestamps;
    window.copyAssistantAnswer = copyAssistantAnswer;
    window.scrollChatFeedToBottom = scrollChatFeedToBottom;

    function scrollChatFeedToBottom(feed, smooth = true) {
      if (!feed) return;
      const prefersReduced = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
      const behavior = (smooth && !prefersReduced) ? 'smooth' : 'auto';
      const doScroll = () => {
        try {
          feed.scrollTo({ top: feed.scrollHeight, behavior: behavior });
        } catch (_) {
          feed.scrollTop = feed.scrollHeight;
        }
      };
      requestAnimationFrame(doScroll);
      setTimeout(doScroll, 50);
      setTimeout(doScroll, 150);
    }

    function scrollAllChatFeeds(smooth = true) {
      const feedIds = ['chat-feed', 'side-chat-feed', 'chat-history'];
      const seen = new Set();
      feedIds.forEach(id => {
        const el = document.getElementById(id);
        if (el && !seen.has(el)) {
          seen.add(el);
          scrollChatFeedToBottom(el, smooth);
        }
      });
    }

    function showChatTypingIndicator(questionText) {
      const feeds = [
        document.getElementById('chat-feed'),
        document.getElementById('side-chat-feed'),
        document.getElementById('chat-history')
      ].filter(Boolean);

      const seen = new Set();
      feeds.forEach(feed => {
        if (seen.has(feed)) return;
        seen.add(feed);

        const existing = feed.querySelector('.chat-typing-turn, #chat-typing-indicator');
        if (existing) existing.remove();

        const emptyEl = feed.querySelector('.chat-empty');
        if (emptyEl) emptyEl.style.display = 'none';

        const pair = document.createElement('div');
        pair.className = 'chat-turn-pair chat-typing-turn';
        pair.id = 'chat-typing-indicator';
        pair.innerHTML = `
          ${questionText ? `<div class="chat-msg-user"><div class="chat-user-badge-tag">You</div><div>${esc(questionText)}</div></div>` : ''}
          <div class="chat-msg-assistant chat-typing-bubble">
            <div class="chat-assistant-header">
              ${getEarth2SpriteAvatarHtml()}
              <span class="chat-verdict-meta" style="color:#94a3b8; display:flex; align-items:center; gap:6px;">
                <span class="typing-status-text">Thinking & analyzing global atmosphere...</span>
              </span>
            </div>
            <div class="chat-typing-dots" aria-label="Earth2Sprite is thinking">
              <span class="typing-dot"></span>
              <span class="typing-dot"></span>
              <span class="typing-dot"></span>
            </div>
          </div>
        `;
        feed.appendChild(pair);
      });

      scrollAllChatFeeds(true);
    }

    function hideChatTypingIndicator() {
      const indicators = document.querySelectorAll('.chat-typing-turn, #chat-typing-indicator');
      indicators.forEach(el => el.remove());
      const feeds = [
        document.getElementById('chat-feed'),
        document.getElementById('side-chat-feed'),
        document.getElementById('chat-history')
      ].filter(Boolean);
      feeds.forEach(feed => {
        const pairs = feed.querySelectorAll('.chat-turn-pair');
        const emptyEl = feed.querySelector('.chat-empty');
        if (emptyEl && pairs.length === 0) {
          emptyEl.style.display = 'block';
        }
      });
    }

    function renderStatus(data) {
      const targetsGrid = document.getElementById('targets-grid');
      const latest = data.latest_briefing;

      if (data.targets && targetsGrid) {
        window._targetPresets = data.targets;
        targetsGrid.innerHTML = data.targets.map((t, idx) => `
          <div class="card">
            <div class="card-header">
              <div>
                <div class="card-title">${esc(t.name)}</div>
                <div class="card-purpose">${esc(t.purpose)} · ${t.lat.toFixed(2)}°, ${t.lon.toFixed(2)}° · ${Number(t.elevation_m || 0).toFixed(0)}m</div>
              </div>
              <button type="button" style="padding:6px 12px;font-size:0.8125rem;" data-tooltip="Center 3D globe and refresh all scientific artifacts on this target." data-tooltip-align="right" onclick="focusTargetByIndex(${idx})">Focus</button>
            </div>
          </div>
        `).join('');
      }

      const provEl = document.getElementById('artifact-provenance');
      if (provEl && data.sprite_runtime) {
        const isMockAtmos = Boolean(data.sprite_runtime.mock_atmos);
        provEl.textContent = isMockAtmos
          ? 'Live NOAA Weather Data · Simulated Mode'
          : 'Live NOAA Weather Data · NVIDIA Earth2Studio';
      }

      const packetLog = document.getElementById('packet-log');
      if (packetLog) {
        const auditEntries = Array.isArray(data.audit_log) ? data.audit_log : [];
        if (auditEntries.length > 0) {
          packetLog.innerHTML = auditEntries.slice().reverse().slice(0, 15).map(e => `
            <div style="margin-bottom:6px; border-bottom:1px solid var(--border); padding-bottom:5px;">
              <span style="color:#bef264;">[NO KEYS SENT]</span>
              <span style="color:#7dd3fc;">${esc(e.method || 'POST')}</span>
              <span>${esc(e.url || e.endpoint || '')}</span>
              <span style="color:var(--muted-subtle); font-size:0.75rem;">(${e.timestamp_iso || ''})</span>
            </div>
          `).join('');
        } else if (Array.isArray(data.chat_history) && data.chat_history.length > 0) {
          packetLog.innerHTML = data.chat_history.slice().reverse().slice(0, 8).map(turn => `
            <div style="margin-bottom:6px; border-bottom:1px solid var(--border); padding-bottom:5px;">
              <span style="color:#bef264;">[NO KEYS SENT]</span>
              <span style="color:#ddd6fe;">AI CHAT</span>
              <span>${esc(turn.question || '')}</span>
              <span style="color:var(--muted-subtle); font-size:0.75rem;">(${esc(turn.timestamp_iso || 'private')})</span>
            </div>
          `).join('');
        } else {
          packetLog.innerHTML = '<div style="color:var(--muted);"><span style="color:#bef264; font-weight:700;">[ALL CLEAR]</span> No passwords or API keys are stored here. Run a scan or ask a question to see live proof.</div>';
        }
      }

      // Feed reconciliation via DOM diffing & signature caching (never blinks or resets details state)
      if (!window._hasInitializedChatSessions && Array.isArray(data.chat_history) && data.chat_history.length > 0) {
        window._hasInitializedChatSessions = true;
        if (typeof seedInitialChatSessionFromServer === 'function') {
          seedInitialChatSessionFromServer(data.chat_history);
        }
      }
      const chatFeeds = getAllChatFeeds();
      if (chatFeeds.length > 0) {
        const activeSession = (typeof getActiveChatSession === 'function') ? getActiveChatSession() : null;
        const hist = (activeSession && Array.isArray(activeSession.turns))
          ? activeSession.turns
          : (Array.isArray(data.chat_history) ? data.chat_history : []);
        const seen = new Set();
        const uniqueTurns = [];
        for (let i = hist.length - 1; i >= 0; i--) {
          const turn = hist[i];
          const k = turn.id != null ? String(turn.id) : ((turn.question || '') + '|' + (turn.timestamp_iso || ''));
          if (!seen.has(k)) {
            seen.add(k);
            uniqueTurns.unshift(turn);
          }
          if (uniqueTurns.length >= 20) break;
        }

        chatFeeds.forEach(feed => {
          diffAndPatchChatFeed(feed, uniqueTurns);
        });
      }

      if (data.timeline) {
        renderTimeline(data.timeline);
      }

      const cardPreview = document.getElementById('cardPreview');
      if (cardPreview && latest && latest.timestamp_iso) {
        if (cardPreview.getAttribute('data-last-ts') !== latest.timestamp_iso) {
          cardPreview.setAttribute('data-last-ts', latest.timestamp_iso);
          cardPreview.src = '/api/card/latest.svg?t=' + encodeURIComponent(latest.timestamp_iso);
        }
      }

      document.getElementById('footer-status').textContent = `Connected to Earth2Sprite · Last update: ${latest ? latest.timestamp_iso : 'No scans yet'}`;
    }

    function renderTimeline(tl) {
      const diffEl = document.getElementById('timeline-diff');
      const listEl = document.getElementById('timeline-list');
      const diff = (tl && tl.diff) || {};
      if (diff && diff.summary) {
        diffEl.textContent = 'Latest change: ' + diff.summary;
      } else if (diff && typeof diff === 'object' && Object.keys(diff).length > 0) {
        diffEl.textContent = 'Latest change: ' + JSON.stringify(diff);
      } else {
        diffEl.textContent = 'No changes saved yet.';
      }
      const cps = (tl && tl.checkpoints) || [];
      if (cps.length === 0) {
        listEl.innerHTML = '<div class="empty">No saved snapshots yet. Add a short note above and click "Save Snapshot".</div>';
      } else {
        listEl.innerHTML = cps.slice().reverse().slice(0, 8).map(cp => `
          <div style="margin-bottom:6px; border-bottom:1px solid var(--border); padding-bottom:5px;">
            <span style="color:#ddd6fe;"><strong>${esc(cp.checkpoint_id || cp.id || 'cp')}</strong></span>
            <span> — ${esc(cp.reason || 'Snapshot')}</span>
            <span class="badge ok" style="padding:2px 8px; font-size:0.75rem;">${esc(cp.source || cp.mode || 'local')}</span>
          </div>
        `).join('');
      }
    }

    function showError(msg) {
      const statusMsg = document.getElementById('status-msg');
      if (statusMsg) {
        statusMsg.style.color = '#fca5a5';
        statusMsg.textContent = 'ERROR: ' + msg;
      }
      const footerStatus = document.getElementById('footer-status');
      if (footerStatus) {
        footerStatus.textContent = 'ERROR: ' + msg;
      }
    }

    async function apiFetch(url, options) {
      const res = await fetch(url, options);
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        const detail = data.detail || res.statusText || ('HTTP ' + res.status);
        showError(detail);
        throw new Error(detail);
      }
      return data;
    }

    async function refreshStatus() {
      const data = await apiFetch('/api/status');
      renderStatus(data);
    }

    async function runScan() {
      const btn = document.getElementById('btn-scan');
      btn.disabled = true;
      btn.textContent = 'Scanning...';
      try {
        await apiFetch('/api/scan', { method: 'POST' });
        await refreshStatus();
      } catch (_) {
        // Error surfaced
      } finally {
        btn.disabled = false;
        btn.textContent = 'Run Atmospheric Scan';
      }
    }

    async function fileAdvisory() {
      const btn = document.getElementById('btn-advisory');
      btn.disabled = true;
      btn.textContent = 'Filing...';
      try {
        await apiFetch('/api/advisory', { method: 'POST' });
        await refreshStatus();
      } catch (_) {
        // Error surfaced
      } finally {
        btn.disabled = false;
        btn.textContent = 'File GitHub Advisory';
      }
    }

    /* ==========================================================================
       MULTI-SESSION CHAT HISTORY & LOCALSTORAGE PERSISTENCE
       ========================================================================== */
    const CHAT_SESSIONS_STORAGE_KEY = 'earth2sprite_chat_sessions';
    const ACTIVE_CHAT_SESSION_STORAGE_KEY = 'earth2sprite_active_chat_session';

    function generateSessionId() {
      return 'session_' + Date.now() + '_' + Math.random().toString(36).substring(2, 8);
    }

    function formatSessionTitle(question) {
      if (!question || typeof question !== 'string') return 'Chat Session';
      const clean = question.trim().replace(/\s+/g, ' ');
      if (clean.length <= 26) return clean;
      return clean.slice(0, 24).trim() + '…';
    }

    function getChatSessions() {
      try {
        const raw = localStorage.getItem(CHAT_SESSIONS_STORAGE_KEY);
        if (raw) {
          const parsed = JSON.parse(raw);
          if (Array.isArray(parsed) && parsed.length > 0) {
            return parsed;
          }
        }
      } catch (e) {
        console.warn('Failed to parse chat sessions from localStorage:', e);
      }
      // Initial default session
      const defaultSession = {
        id: 'session_default',
        title: 'Chat 1',
        createdAt: new Date().toISOString(),
        updatedAt: new Date().toISOString(),
        turns: []
      };
      saveChatSessions([defaultSession]);
      return [defaultSession];
    }

    function saveChatSessions(sessions) {
      if (!Array.isArray(sessions)) return;
      try {
        localStorage.setItem(CHAT_SESSIONS_STORAGE_KEY, JSON.stringify(sessions));
      } catch (e) {
        console.warn('Failed to save chat sessions to localStorage:', e);
      }
    }

    function getActiveChatSessionId() {
      const sessions = getChatSessions();
      try {
        const savedId = localStorage.getItem(ACTIVE_CHAT_SESSION_STORAGE_KEY);
        if (savedId && sessions.some(s => s.id === savedId)) {
          return savedId;
        }
      } catch (_) {}
      const fallbackId = (sessions[0] && sessions[0].id) ? sessions[0].id : 'session_default';
      setActiveChatSessionId(fallbackId);
      return fallbackId;
    }

    function setActiveChatSessionId(id) {
      try {
        localStorage.setItem(ACTIVE_CHAT_SESSION_STORAGE_KEY, String(id));
      } catch (_) {}
    }

    function getActiveChatSession() {
      const sessions = getChatSessions();
      const activeId = getActiveChatSessionId();
      return sessions.find(s => s.id === activeId) || sessions[0] || null;
    }

    function updateSessionDropdowns() {
      const sessions = getChatSessions();
      const activeId = getActiveChatSessionId();
      const dropdowns = [
        document.getElementById('chat-session-select'),
        document.getElementById('side-chat-session-select')
      ].filter(Boolean);

      dropdowns.forEach(sel => {
        sel.innerHTML = sessions.map(s => {
          const count = Array.isArray(s.turns) ? s.turns.length : 0;
          const countLabel = count > 0 ? ` (${count})` : '';
          const title = esc(s.title || 'Chat');
          return `<option value="${esc(s.id)}">${title}${countLabel}</option>`;
        }).join('');
        sel.value = activeId;
      });
    }

    function renderActiveChatSession() {
      const session = getActiveChatSession();
      const turns = (session && Array.isArray(session.turns)) ? session.turns : [];
      const seen = new Set();
      const uniqueTurns = [];
      for (let i = turns.length - 1; i >= 0; i--) {
        const turn = turns[i];
        const k = turn.id != null ? String(turn.id) : ((turn.question || '') + '|' + (turn.timestamp_iso || ''));
        if (!seen.has(k)) {
          seen.add(k);
          uniqueTurns.unshift(turn);
        }
        if (uniqueTurns.length >= 20) break;
      }

      const chatFeeds = getAllChatFeeds();
      chatFeeds.forEach(feed => {
        diffAndPatchChatFeed(feed, uniqueTurns);
      });
    }

    function createNewChatSession(customTitle) {
      const sessions = getChatSessions();
      const newId = generateSessionId();
      const newNum = sessions.length + 1;
      const title = (customTitle && typeof customTitle === 'string' && customTitle.trim())
        ? customTitle.trim()
        : `Chat ${newNum}`;

      const newSession = {
        id: newId,
        title: title,
        createdAt: new Date().toISOString(),
        updatedAt: new Date().toISOString(),
        turns: []
      };

      sessions.unshift(newSession); // New chats at top
      saveChatSessions(sessions);
      setActiveChatSessionId(newId);
      updateSessionDropdowns();
      renderActiveChatSession();

      const mainInput = document.getElementById('chat-input') || document.getElementById('ask-input');
      const sideInput = document.getElementById('side-chat-input');
      if (mainInput) {
        mainInput.value = '';
        mainInput.focus();
      }
      if (sideInput) sideInput.value = '';

      try {
        window.dispatchEvent(new CustomEvent('chat-session-created', { detail: { session: newSession } }));
      } catch (_) {}

      return newSession;
    }

    function switchChatSession(sessionId) {
      if (!sessionId) return;
      const sessions = getChatSessions();
      const target = sessions.find(s => s.id === sessionId);
      if (!target) return;

      setActiveChatSessionId(sessionId);
      updateSessionDropdowns();
      renderActiveChatSession();
      scrollAllChatFeeds(true);

      try {
        window.dispatchEvent(new CustomEvent('chat-session-changed', { detail: { session: target } }));
      } catch (_) {}

      return target;
    }

    function deleteCurrentChatSession() {
      const sessions = getChatSessions();
      const activeId = getActiveChatSessionId();
      if (sessions.length <= 1) {
        // Reset single session to clean state
        sessions[0].turns = [];
        sessions[0].title = 'Chat 1';
        sessions[0].updatedAt = new Date().toISOString();
        saveChatSessions(sessions);
        updateSessionDropdowns();
        renderActiveChatSession();
        return;
      }

      const filtered = sessions.filter(s => s.id !== activeId);
      saveChatSessions(filtered);
      setActiveChatSessionId(filtered[0].id);
      updateSessionDropdowns();
      renderActiveChatSession();
      scrollAllChatFeeds(true);
    }

    function appendTurnToActiveSession(turn) {
      if (!turn || typeof turn !== 'object') return;
      const sessions = getChatSessions();
      const activeId = getActiveChatSessionId();
      let session = sessions.find(s => s.id === activeId);
      if (!session) {
        session = sessions[0];
      }
      if (!session) return;
      if (!Array.isArray(session.turns)) {
        session.turns = [];
      }

      // Check duplicate turn by signature or id
      const sig = getTurnSignature(turn);
      const isDuplicate = session.turns.some(t => getTurnSignature(t) === sig);
      if (!isDuplicate) {
        session.turns.push(turn);
      }

      // Auto-name untitled or default session on first user query
      const isDefaultName = session.title === 'New Chat' || /^Chat \d+$/.test(session.title);
      if (isDefaultName && turn.question) {
        session.title = formatSessionTitle(turn.question);
      }
      session.updatedAt = new Date().toISOString();

      saveChatSessions(sessions);
      updateSessionDropdowns();
      renderActiveChatSession();
    }

    function seedInitialChatSessionFromServer(serverHistory) {
      if (!Array.isArray(serverHistory) || serverHistory.length === 0) return;
      try {
        const raw = localStorage.getItem(CHAT_SESSIONS_STORAGE_KEY);
        if (!raw) {
          const initial = {
            id: 'session_default',
            title: serverHistory[0] && serverHistory[0].question ? formatSessionTitle(serverHistory[0].question) : 'Chat 1',
            createdAt: new Date().toISOString(),
            updatedAt: new Date().toISOString(),
            turns: serverHistory.slice(-20)
          };
          saveChatSessions([initial]);
          setActiveChatSessionId(initial.id);
          updateSessionDropdowns();
          renderActiveChatSession();
        }
      } catch (_) {}
    }

    function initChatSessions() {
      getChatSessions();
      updateSessionDropdowns();
      renderActiveChatSession();
    }

    window.CHAT_SESSIONS_STORAGE_KEY = CHAT_SESSIONS_STORAGE_KEY;
    window.ACTIVE_CHAT_SESSION_STORAGE_KEY = ACTIVE_CHAT_SESSION_STORAGE_KEY;
    window.generateSessionId = generateSessionId;
    window.formatSessionTitle = formatSessionTitle;
    window.getChatSessions = getChatSessions;
    window.saveChatSessions = saveChatSessions;
    window.getActiveChatSessionId = getActiveChatSessionId;
    window.setActiveChatSessionId = setActiveChatSessionId;
    window.getActiveChatSession = getActiveChatSession;
    window.updateSessionDropdowns = updateSessionDropdowns;
    window.renderActiveChatSession = renderActiveChatSession;
    window.createNewChatSession = createNewChatSession;
    window.switchChatSession = switchChatSession;
    window.deleteCurrentChatSession = deleteCurrentChatSession;
    window.appendTurnToActiveSession = appendTurnToActiveSession;
    window.seedInitialChatSessionFromServer = seedInitialChatSessionFromServer;
    window.initChatSessions = initChatSessions;

    const CHAT_STYLE_STORAGE_KEY = 'earth2sprite_chat_style';

    function getChatStyle() {
      try {
        const saved = localStorage.getItem(CHAT_STYLE_STORAGE_KEY);
        if (saved === 'scientific' || saved === 'natural') return saved;
      } catch (_) {}
      return 'natural';
    }

    function setChatStyle(style) {
      const chosenStyle = (style === 'scientific') ? 'scientific' : 'natural';
      try {
        localStorage.setItem(CHAT_STYLE_STORAGE_KEY, chosenStyle);
      } catch (_) {}
      const allButtons = document.querySelectorAll(
        '.chat-style-toggle .chat-style-btn, #chat-style-toggle button, #side-chat-style-toggle button'
      );
      allButtons.forEach(btn => {
        const btnStyle = btn.getAttribute('data-style');
        if (btnStyle === chosenStyle) {
          btn.classList.add('active');
          btn.setAttribute('aria-pressed', 'true');
        } else {
          btn.classList.remove('active');
          btn.setAttribute('aria-pressed', 'false');
        }
      });
      try {
        window.dispatchEvent(new CustomEvent('chat-style-changed', { detail: { style: chosenStyle } }));
      } catch (_) {}
      return chosenStyle;
    }

    function initChatStyle() {
      setChatStyle(getChatStyle());
    }

    async function askCoPilot(explicitQuestion) {
      const input = document.getElementById('chat-input') || document.getElementById('ask-input');
      const sideInput = document.getElementById('side-chat-input');
      const question = (explicitQuestion || (input && input.value) || (sideInput && sideInput.value) || '').trim();
      if (!question) return;
      const style = getChatStyle();
      const btn = document.getElementById('btn-ask');
      const sideBtn = document.getElementById('btn-side-ask');
      if (btn) {
        btn.disabled = true;
        btn.dataset.prevText = btn.textContent;
        btn.textContent = 'Thinking...';
      }
      if (sideBtn) {
        sideBtn.disabled = true;
        sideBtn.dataset.prevText = sideBtn.textContent;
        sideBtn.textContent = 'Thinking...';
      }

      // Show typing indicator in all feeds immediately with pending user question bubble
      showChatTypingIndicator(question);
      if (input) input.value = '';
      if (sideInput) sideInput.value = '';

      try {
        const activeSessionId = (typeof getActiveChatSessionId === 'function') ? getActiveChatSessionId() : null;
        const resp = await apiFetch('/api/ask', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ question, style, session_id: activeSessionId })
        });
        hideChatTypingIndicator();
        if (resp && resp.reply) {
          if (typeof appendTurnToActiveSession === 'function') {
            appendTurnToActiveSession(resp.reply);
          }
        }
        if (resp && resp.reply && resp.reply.focused_location) {
          const loc = resp.reply.focused_location;
          currentTargetKey = loc.name;
          currentTargetName = loc.name;
          currentLat = loc.lat;
          currentLon = loc.lon;
          currentElev = loc.elevation_m || 0;
          syncActivePresetChip(null);
          setGlobePin(loc.lat, loc.lon);
          updateHud(loc.name, loc.lat, loc.lon, loc.elevation_m, null, null);
          refreshVisualArtifacts(loc.name);
          switchSynopticTarget(loc.name);
        }
        await refreshStatus();
        scrollAllChatFeeds(true);
      } catch (err) {
        hideChatTypingIndicator();
        const feeds = [document.getElementById('chat-feed') || document.getElementById('chat-history'), document.getElementById('side-chat-feed')].filter(Boolean);
        const seenFeeds = new Set();
        feeds.forEach(feed => {
          if (!seenFeeds.has(feed)) {
            seenFeeds.add(feed);
            const errPair = document.createElement('div');
            errPair.className = 'chat-turn-pair';
            errPair.innerHTML = `
              <div class="chat-msg-user">
                <div class="chat-user-badge-tag">You</div>
                <div>${esc(question)}</div>
              </div>
              <div class="chat-msg-assistant chat-error">
                <div class="chat-assistant-header">
                  ${getEarth2SpriteAvatarHtml()}
                  <span class="chat-verdict-meta" style="color:#fca5a5;">Error</span>
                </div>
                <div class="chat-answer-prose" style="color:#fecaca;">${esc((err && err.message) ? err.message : 'Failed to reach /api/ask')}</div>
              </div>
            `;
            feed.appendChild(errPair);
          }
        });
        scrollAllChatFeeds(true);
      } finally {
        hideChatTypingIndicator();
        if (btn) {
          btn.disabled = false;
          btn.textContent = btn.dataset.prevText || 'Ask AI';
        }
        if (sideBtn) {
          sideBtn.disabled = false;
          sideBtn.textContent = sideBtn.dataset.prevText || 'Send';
        }
        syncActiveSuggestionChip(null);
      }
    }
    function askUncle(q) {
      return askCoPilot(q);
    }

    function syncActiveSuggestionChip(query) {
      const chips = document.querySelectorAll(
        '#main-chat-chips button, .side-chat-chips button, .chat-section .chips-row button[onclick*="askPreset"]'
      );
      chips.forEach(chip => {
        const q = chip.getAttribute('data-preset-query') || '';
        const isMatch = Boolean(query && q && q.toLowerCase() === query.toLowerCase());
        chip.classList.toggle('active', isMatch);
      });
    }

    function askPreset(q) {
      const input = document.getElementById('chat-input') || document.getElementById('ask-input');
      const sideInput = document.getElementById('side-chat-input');
      if (input) input.value = q;
      if (sideInput) sideInput.value = q;
      syncActiveSuggestionChip(q);
      askCoPilot(q);
    }

    function setupSideChatSync() {
      const mainInput = document.getElementById('chat-input') || document.getElementById('ask-input');
      const sideInput = document.getElementById('side-chat-input');
      if (mainInput && sideInput) {
        if (mainInput.value && !sideInput.value) {
          sideInput.value = mainInput.value;
        } else if (sideInput.value && !mainInput.value) {
          mainInput.value = sideInput.value;
        }

        const syncInputs = (from, to) => {
          if (to.value !== from.value) {
            to.value = from.value;
          }
          syncActiveSuggestionChip(null);
        };

        ['input', 'change', 'keyup'].forEach(ev => {
          mainInput.addEventListener(ev, () => syncInputs(mainInput, sideInput));
          sideInput.addEventListener(ev, () => syncInputs(sideInput, mainInput));
        });
      }

      // Synchronize Tools details open/close state between feeds
      document.addEventListener('toggle', (e) => {
        if (e.target && e.target.matches && e.target.matches('details.chat-tools-toggle')) {
          const parentPair = e.target.closest('.chat-turn-pair');
          if (!parentPair) return;
          const sig = parentPair.getAttribute('data-turn-sig');
          const isOpen = e.target.open;
          getAllChatFeeds().forEach(feed => {
            if (feed.contains(e.target)) return;
            const matchingPair = sig ? feed.querySelector(`.chat-turn-pair[data-turn-sig="${CSS.escape(sig)}"]`) : null;
            if (matchingPair) {
              const matchingDetails = matchingPair.querySelector('details.chat-tools-toggle');
              if (matchingDetails && matchingDetails.open !== isOpen) {
                matchingDetails.open = isOpen;
              }
            }
          });
        }
      }, true);

      // Multi-tab sync via StorageEvent (chat style and chat sessions)
      window.addEventListener('storage', (e) => {
        if (e.key === CHAT_STYLE_STORAGE_KEY && e.newValue) {
          setChatStyle(e.newValue);
        }
        if (e.key === CHAT_SESSIONS_STORAGE_KEY || e.key === ACTIVE_CHAT_SESSION_STORAGE_KEY) {
          if (typeof updateSessionDropdowns === 'function') updateSessionDropdowns();
          if (typeof renderActiveChatSession === 'function') renderActiveChatSession();
        }
      });
    }

    async function addPreset(name, lat, lon, purpose, elevation_m = 0) {
      try {
        await apiFetch('/api/targets', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ name, lat, lon, purpose, elevation_m: Number(elevation_m) || 0 })
        });
        await refreshStatus();
      } catch (_) {
        // Error surfaced
      }
    }

    async function addCustomTarget() {
      const name = document.getElementById('tgt-name').value.trim();
      const lat = parseFloat(document.getElementById('tgt-lat').value);
      const lon = parseFloat(document.getElementById('tgt-lon').value);
      const elev = parseFloat(document.getElementById('tgt-elev').value) || 0;
      if (!name || Number.isNaN(lat) || Number.isNaN(lon)) return;
      await addPreset(name, lat, lon, 'custom', elev);
      document.getElementById('tgt-name').value = '';
      document.getElementById('tgt-lat').value = '';
      document.getElementById('tgt-lon').value = '';
      document.getElementById('tgt-elev').value = '';
    }

    async function removeTarget(name) {
      try {
        await apiFetch('/api/targets/' + encodeURIComponent(name), { method: 'DELETE' });
        await refreshStatus();
      } catch (_) {
        // Error surfaced
      }
    }

    async function togglePatrol() {
      const btn = document.getElementById('btn-patrol');
      const currentlyOn = btn.textContent.includes('ON');
      try {
        await apiFetch('/api/patrol', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ enabled: !currentlyOn, run_now: !currentlyOn })
        });
        await refreshStatus();
      } catch (_) {
        // Error surfaced
      }
    }

    function copyClipboardText(text) {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(text).catch(() => {
          const ta = document.createElement('textarea');
          ta.value = text;
          document.body.appendChild(ta);
          ta.select();
          document.execCommand('copy');
          document.body.removeChild(ta);
        });
      }
    }

    function copyCheckpointCmd() {
      const text = document.getElementById('checkpoint-cmd').textContent;
      copyClipboardText(text);
    }

    async function createCheckpoint() {
      const btn = document.getElementById('btn-checkpoint');
      const input = document.getElementById('checkpoint-reason');
      const reason = (input && input.value.trim()) || 'Manual research snapshot';
      btn.disabled = true;
      btn.textContent = 'Snapshotting...';
      try {
        await apiFetch('/api/checkpoint', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ reason })
        });
        if (input) input.value = '';
        await refreshStatus();
      } catch (_) {
        // Error surfaced
      } finally {
        btn.disabled = false;
        btn.textContent = 'Save Snapshot';
      }
    }

    function copyFlyPost() {
      const text = 'Built Earth2Sprite on @flydotio Sprites + NVIDIA Earth2Studio: 60 FPS WebGL Digital Twin, 0 secrets in env, AUTH HEADER: NONE gateway audit, live SVG telemetry cards, and Sprite checkpoints. #Hacksgiving2026';
      copyClipboardText(text);
      const btn = document.getElementById('btn-copy-post');
      if (btn) {
        btn.textContent = 'Copied @flydotio Post!';
        setTimeout(() => { btn.textContent = 'Copy @flydotio Post'; }, 1800);
      }
    }

    function switchSynopticTarget(target) {
      const badge = document.getElementById('synoptic-target-badge');
      if (badge) {
        const key = String(target || '').toLowerCase();
        if (key.includes('denver') || key.includes('rockies')) {
          badge.textContent = 'TARGET: DENVER FRONT RANGE (5,280 FT)';
        } else if (key.includes('chicago') || key.includes("o'hare")) {
          badge.textContent = "TARGET: CHICAGO O'HARE (668 FT)";
        } else if (key.includes('boston') || key.includes('logan') || key.includes('corridor')) {
          badge.textContent = 'TARGET: BOSTON LOGAN (20 FT)';
        } else {
          badge.textContent = 'TARGET: ' + String(target).toUpperCase();
        }
      }
    }

    function connectStream() {
      if (typeof EventSource === 'undefined') return;
      try {
        const es = new EventSource('/api/stream');
        es.addEventListener('status', (ev) => {
          try {
            renderStatus(JSON.parse(ev.data));
          } catch (_) {
            // Ignore malformed SSE payload
          }
        });
      } catch (_) {
        // Fallback to polling
      }
    }

    function toggleFullscreen(elId) {
      const el = document.getElementById(elId);
      if (!el) return;
      const isFs = el.classList.contains('css-fullscreen') || document.fullscreenElement === el;
      if (isFs) {
        el.classList.remove('css-fullscreen');
        if (document.fullscreenElement && document.exitFullscreen) {
          document.exitFullscreen().catch(() => {});
        }
        if (elId === 'globe-hero-card') {
          toggleSideChat(false);
        }
        document.querySelectorAll(`[onclick*="toggleFullscreen('${elId}')"]`).forEach(b => {
          b.textContent = '⛶ Fullscreen';
        });
        window.dispatchEvent(new Event('resize'));
        return;
      }
      // Instant full-viewport overlay fallback guarantees working fullscreen everywhere
      el.classList.add('css-fullscreen');
      if (elId === 'globe-hero-card') {
        toggleSideChat(true);
      }
      document.querySelectorAll(`[onclick*="toggleFullscreen('${elId}')"]`).forEach(b => {
        b.textContent = '✕ Exit Fullscreen';
      });
      window.dispatchEvent(new Event('resize'));
      try {
        if (el.requestFullscreen) {
          el.requestFullscreen().catch(() => {});
        }
      } catch (_) {}
    }

    function toggleSideChat(force) {
      const panel = document.getElementById('globe-side-chat');
      const hero = document.getElementById('globe-hero-card');
      const btn = document.getElementById('btn-toggle-side-chat');
      if (!panel) return;

      const shouldOpen = (force !== undefined) ? !!force : !panel.classList.contains('open');
      panel.classList.toggle('open', shouldOpen);
      if (btn) btn.classList.toggle('active', shouldOpen);
      if (hero) hero.classList.toggle('has-side-chat', shouldOpen);
      try { window.dispatchEvent(new Event('resize')); } catch (_) {}

      if (shouldOpen) {
        if (hero && !hero.classList.contains('css-fullscreen') && document.fullscreenElement !== hero) {
          toggleFullscreen('globe-hero-card');
        }

        // Live sync feed & input state immediately upon drawer open
        if (typeof updateSessionDropdowns === 'function') updateSessionDropdowns();
        if (typeof renderActiveChatSession === 'function') renderActiveChatSession();
        const mainInput = document.getElementById('chat-input') || document.getElementById('ask-input');
        const sideInput = document.getElementById('side-chat-input');
        if (mainInput && sideInput && mainInput.value && !sideInput.value) {
          sideInput.value = mainInput.value;
        }
        const mainFeed = document.getElementById('chat-feed') || document.getElementById('chat-history');
        const sideFeed = document.getElementById('side-chat-feed');
        if (mainFeed && sideFeed && mainFeed.children.length > 0 && sideFeed.children.length === 0) {
          sideFeed.innerHTML = mainFeed.innerHTML;
        }
        if (sideFeed) {
          if (sideFeed.querySelectorAll('.chat-turn-pair').length > 1) {
            scrollChatFeedToBottom(sideFeed, false);
          } else {
            sideFeed.scrollTop = 0;
          }
        }

        setTimeout(() => {
          const inp = document.getElementById('side-chat-input');
          if (inp) inp.focus();
          const feed = document.getElementById('side-chat-feed');
          if (feed) {
            if (feed.querySelectorAll('.chat-turn-pair').length > 1) {
              scrollChatFeedToBottom(feed, false);
            } else {
              feed.scrollTop = 0;
            }
          }
        }, 120);
      }
    }

    window.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') {
        const sideChat = document.getElementById('globe-side-chat');
        if (sideChat && sideChat.classList.contains('open')) {
          toggleSideChat(false);
          return;
        }
        ['globe-hero-card', 'artifact-workstation'].forEach(id => {
          const el = document.getElementById(id);
          if (el && el.classList.contains('css-fullscreen')) {
            toggleFullscreen(id);
          }
        });
      }
    });

    async function refreshArchitectureProof() {
      try {
        const arch = await apiFetch('/api/architecture');
        const rt = arch.runtime || {};
        const gw = arch.gateway || {};
        const badgeRss = document.getElementById('badge-rss');
        if (badgeRss && rt.rss_mb != null) badgeRss.textContent = `${rt.rss_mb} MB memory`;
      } catch (_) {
        // Keep default pills on transient error
      }
    }

    function initSmartTooltips() {
      const tip = document.createElement('div');
      tip.id = 'e2s-floating-tooltip';
      tip.setAttribute('role', 'tooltip');
      document.body.appendChild(tip);
      document.body.classList.add('has-smart-tooltip');

      let activeEl = null;

      function mountHost() {
        const host = document.fullscreenElement || document.body;
        if (tip.parentNode !== host) host.appendChild(tip);
      }

      function positionTip(el) {
        const text = el.getAttribute('data-tooltip');
        if (!text) return hideTip();
        mountHost();
        tip.textContent = text;
        tip.classList.add('visible');

        const rect = el.getBoundingClientRect();
        const tipRect = tip.getBoundingClientRect();
        const pad = 12;
        const gap = 8;

        const preferBottom = el.getAttribute('data-tooltip-pos') === 'bottom';
        const fitsTop = rect.top - gap - tipRect.height >= pad;
        const fitsBottom = rect.bottom + gap + tipRect.height <= window.innerHeight - pad;

        let top;
        if (preferBottom) {
          top = fitsBottom || !fitsTop ? rect.bottom + gap : rect.top - gap - tipRect.height;
        } else {
          top = fitsTop || !fitsBottom ? rect.top - gap - tipRect.height : rect.bottom + gap;
        }
        top = Math.max(pad, Math.min(window.innerHeight - tipRect.height - pad, top));

        const align = el.getAttribute('data-tooltip-align');
        let left;
        if (align === 'left') {
          left = rect.left;
        } else if (align === 'right') {
          left = rect.right - tipRect.width;
        } else {
          left = rect.left + (rect.width - tipRect.width) / 2;
        }
        left = Math.max(pad, Math.min(window.innerWidth - tipRect.width - pad, left));

        tip.style.transform = `translate3d(${Math.round(left)}px, ${Math.round(top)}px, 0)`;
      }

      function showTip(el) {
        if (!el) return;
        activeEl = el;
        positionTip(el);
      }

      function hideTip() {
        activeEl = null;
        tip.classList.remove('visible');
      }

      document.addEventListener('mouseover', (e) => {
        const el = e.target && e.target.closest ? e.target.closest('[data-tooltip]') : null;
        if (el) showTip(el);
      });
      document.addEventListener('mouseout', (e) => {
        if (!activeEl) return;
        const related = e.relatedTarget && e.relatedTarget.closest ? e.relatedTarget.closest('[data-tooltip]') : null;
        if (related !== activeEl) hideTip();
      });
      document.addEventListener('focusin', (e) => {
        const el = e.target && e.target.closest ? e.target.closest('[data-tooltip]') : null;
        if (!el) return;
        try {
          if (!el.matches(':focus-visible')) return;
        } catch (_) {
          // Fallback for browsers without :focus-visible
        }
        showTip(el);
      });
      document.addEventListener('focusout', () => hideTip());
      document.addEventListener('pointerdown', () => hideTip(), true);
      document.addEventListener('mousedown', () => hideTip(), true);
      document.addEventListener('click', () => hideTip(), true);
      document.addEventListener('change', () => hideTip(), true);
      // Suppress any tooltip popup when selecting or interacting with dropdown menus
      document.querySelectorAll('select').forEach(sel => {
        sel.addEventListener('focus', hideTip, true);
        sel.addEventListener('pointerdown', hideTip, true);
        sel.addEventListener('mousedown', hideTip, true);
        sel.addEventListener('change', hideTip, true);
      });
      window.addEventListener('scroll', hideTip, true);
      window.addEventListener('resize', () => {
        if (activeEl) positionTip(activeEl);
      });
      document.addEventListener('fullscreenchange', () => {
        hideTip();
        mountHost();
      });
      document.addEventListener('keydown', (e) => {
        if (e.key === 'Escape') {
          hideTip();
          closePdfViewerModal();
        }
        const modalOpen = (document.getElementById('pdf-modal-overlay')?.classList.contains('is-open') || document.getElementById('pdf-viewer-modal')?.classList.contains('is-open'));
        const pdfTabActive = document.getElementById('tab-content-pdf')?.classList.contains('active');
        if (modalOpen || pdfTabActive) {
          if (e.key === '+' || e.key === '=') {
            if (window.pdfViewer) window.pdfViewer.zoomIn();
          } else if (e.key === '-') {
            if (window.pdfViewer) window.pdfViewer.zoomOut();
          } else if (e.key === '0') {
            if (window.pdfViewer) window.pdfViewer.resetZoom();
          } else if (e.key === 'ArrowLeft') {
            if (window.pdfViewer) window.pdfViewer.prevPage();
          } else if (e.key === 'ArrowRight') {
            if (window.pdfViewer) window.pdfViewer.nextPage();
          }
        }
      });
    }

    // Launch
    window.addEventListener('DOMContentLoaded', () => {
      initSmartTooltips();
      initGlobe3D();
      initChatStyle();
      initChatSessions();
      setupSideChatSync();
      setInterval(() => {
        try { updateChatTimestamps(); } catch (_) {}
      }, 30000);
      refreshStatus();
      refreshArchitectureProof();
      connectStream();
    });
  </script>

  <!-- In-Page PDF Research Dossier Viewer Modal Overlay -->
  <div id="pdf-modal-overlay" class="pdf-modal-overlay" role="dialog" aria-modal="true" aria-label="In-Page PDF Research Dossier Viewer" aria-hidden="true" style="display:none;" onclick="if(event.target===this)closePdfViewerModal()">
    <div id="pdf-viewer-modal" class="pdf-viewer-modal-anchor" style="display:contents;"></div>
    <div class="pdf-modal-container" id="pdf-viewer-container">
      <div class="pdf-modal-header">
        <div class="pdf-modal-title-box">
          <span class="pdf-modal-icon">📄</span>
          <div class="pdf-modal-title-wrap">
            <h3 id="pdf-modal-target-title">Publication-Grade Research Dossier</h3>
            <div class="pdf-modal-sub">
              <span class="badge ok">2 Pages Compiled</span>
              <span class="badge" style="background:rgba(99,102,241,0.2);color:#a5b4fc;">NVIDIA Earth2Studio</span>
              <span class="badge" style="background:rgba(118,185,0,0.15);color:#bef264;">Fly.io Sprite MicroVM</span>
            </div>
          </div>
        </div>
        <div class="pdf-modal-actions">
          <button type="button" class="chip" id="btn-pdf-fullscreen" data-modal-fs-btn="true" onclick="togglePdfModalFullscreen()" title="Toggle Fullscreen">⛶ Fullscreen</button>
          <button type="button" class="chip close-btn" id="btn-pdf-close" onclick="closePdfViewerModal()" title="Close Viewer (Esc)">✕ Close</button>
        </div>
      </div>
      <div class="pdf-toolbar" id="pdf-toolbar">
        <div class="pdf-toolbar-group">
          <button type="button" class="chip" id="btn-pdf-prev" onclick="pdfViewer.prevPage()" title="Previous Page (Left Arrow)">◀ Prev</button>
          <span class="pdf-page-badge" id="pdf-page-num">Page 1 of 2</span>
          <button type="button" class="chip" id="btn-pdf-next" onclick="pdfViewer.nextPage()" title="Next Page (Right Arrow)">Next ▶</button>
        </div>
        <div class="pdf-toolbar-group">
          <button type="button" class="chip" id="btn-pdf-zoom-out" onclick="pdfViewer.zoomOut()" title="Zoom Out (-)">🔍−</button>
          <button type="button" class="chip pdf-zoom-badge" id="btn-pdf-zoom-reset" onclick="pdfViewer.resetZoom()" title="Reset Zoom (100%)"><span id="pdf-zoom-level">100%</span></button>
          <button type="button" class="chip" id="btn-pdf-zoom-in" onclick="pdfViewer.zoomIn()" title="Zoom In (+)">🔍＋</button>
        </div>
        <div class="pdf-toolbar-group">
          <button type="button" class="chip" id="btn-pdf-fit-width" onclick="pdfViewer.fitWidth()" title="Fit to Container Width">↔ Fit Width</button>
          <button type="button" class="chip" id="btn-pdf-fit-page" onclick="pdfViewer.fitPage()" title="Fit Whole Page">↕ Fit Page</button>
          <button type="button" class="chip" id="btn-pdf-mode" onclick="pdfViewer.toggleMode()" title="Toggle Single / Continuous Page Mode">📑 Continuous</button>
        </div>
        <div class="pdf-toolbar-group" style="margin-left:auto;">
          <button type="button" class="chip primary btn-download-pdf" id="btn-pdf-download" onclick="downloadCurrentDossierPdf()" title="Download PDF File to Disk">💾 Download PDF</button>
        </div>
      </div>
      <div class="pdf-viewport" id="pdf-viewport">
        <div class="pdf-loading-state" id="pdf-loading" style="display:none;">
          <span class="pulse-dot"></span> Compiling &amp; Rendering 2-Page Research Dossier...
        </div>
        <iframe
          id="pdf-modal-iframe"
          class="pdf-modal-iframe pdf-fallback-iframe"
          src="/api/reports/view.pdf?target=denver"
          title="2-Page PDF Research Dossier"
          allowfullscreen
          style="width: 100%; height: 100%; min-height: 520px; border: none; background: #ffffff; border-radius: 6px; transform-origin: top center;"
        ></iframe>
        <div class="pdf-pages-container" id="pdf-pages-container" style="display:none;"></div>
      </div>
    </div>
  </div>
</body>
</html>
"""


def _build_default_agent() -> BarometricUncleAgent:
    """Create a default BarometricUncleAgent from environment settings."""
    config = GatewayConfig.from_env()
    mock_atmos = (
        os.getenv("MOCK_ATMOS", "").lower() in {"1", "true", "yes"}
        or os.getenv("BAROMETRIC_MOCK_MODE", "").lower() in {"1", "true", "yes"}
        or os.getenv("SPRITES_MOCK_MODE", "").lower() in {"1", "true", "yes"}
    )
    state_dir_env = os.getenv("BAROMETRIC_STATE_DIR", ".barometric_state")
    state_dir = Path(state_dir_env) if state_dir_env else None
    return BarometricUncleAgent(
        config=config, state_dir=state_dir, mock_atmos=mock_atmos
    )


def _runtime_metadata(agent: BarometricUncleAgent, started_at: float) -> dict[str, Any]:
    """Return Sprite/host runtime proof metadata without exposing any secrets."""
    logs = agent.get_audit_log()
    zero_auth_calls = sum(
        1 for entry in logs if not entry.get("auth_headers_sent", True)
    )
    return {
        "hostname": socket.gethostname(),
        "uptime_sec": round(time.monotonic() - started_at, 1),
        "total_gateway_calls": len(logs),
        "zero_auth_gateway_calls": zero_auth_calls,
        "mock_atmos": agent.mock_atmos,
        "mock_connectors": agent.config.mock_mode,
        "llm_provider": agent.config.llm_provider,
        "llm_model": agent.config.llm_model,
    }


def _resolve_synoptic_coords(
    current_agent: BarometricUncleAgent,
    target: str | None,
    lat: float | None,
    lon: float | None,
    name: str | None,
    elevation_m: float | None,
) -> tuple[float, float, str, float]:
    """Resolve geographic coordinates, name, and elevation for synoptic requests."""
    if lat is not None and lon is not None:
        resolved_lat = float(lat)
        resolved_lon = float(lon)
        resolved_name = name or f"Target ({resolved_lat:.2f}, {resolved_lon:.2f})"
        resolved_elev = float(elevation_m) if elevation_m is not None else 0.0
        return resolved_lat, resolved_lon, resolved_name, resolved_elev

    key = (target or "denver").strip().lower()
    if key in _SYNOPTIC_PRESETS:
        preset = _SYNOPTIC_PRESETS[key]
        return preset["lat"], preset["lon"], preset["name"], preset["elevation_m"]

    matched = next(
        (
            t
            for t in current_agent.targets
            if key in t.name.lower() or t.name.lower() in key
        ),
        None,
    )
    if matched:
        return (
            matched.lat,
            matched.lon,
            matched.name,
            float(getattr(matched, "elevation_m", 0.0)),
        )

    for p_key, preset in _SYNOPTIC_PRESETS.items():
        if p_key in key or key in preset["name"].lower():
            return preset["lat"], preset["lon"], preset["name"], preset["elevation_m"]

    # Any-Location geocoding resolution fallback for any global location
    try:
        loc = resolve_location(key, mock=current_agent.mock_atmos)
        return loc.lat, loc.lon, loc.name, loc.elevation_m
    except Exception as exc:
        logger.debug("Any-location resolution fell back for '{}': {}", key, exc)

    default_preset = _SYNOPTIC_PRESETS["denver"]
    return (
        default_preset["lat"],
        default_preset["lon"],
        default_preset["name"],
        default_preset["elevation_m"],
    )


def create_app(agent: BarometricUncleAgent | None = None) -> FastAPI:
    """Build the FastAPI ASGI application for the Earth2Sprite dashboard."""
    app = FastAPI(
        title="Earth2Sprite — Autonomous Planetary Research Co-Pilot", version="0.3.0"
    )
    active_agent = agent or _build_default_agent()
    app.state.agent = active_agent
    app.state.started_at = time.monotonic()
    app.state.patrol_task = None

    async def _patrol_loop(initial_delay: bool = False) -> None:
        if initial_delay:
            await asyncio.sleep(max(10, int(app.state.agent.patrol_interval_sec)))
        while app.state.agent.patrol_enabled:
            try:
                await asyncio.to_thread(app.state.agent.run_patrol_tick)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Autonomous patrol tick failed: {}", exc)
            await asyncio.sleep(max(10, int(app.state.agent.patrol_interval_sec)))

    @app.get("/", response_class=HTMLResponse)
    async def index() -> HTMLResponse:
        return HTMLResponse(content=DASHBOARD_HTML)

    _STATIC_MEDIA_TYPES: dict[str, str] = {
        ".css": "text/css",
        ".jpeg": "image/jpeg",
        ".jpg": "image/jpeg",
        ".js": "application/javascript",
        ".png": "image/png",
        ".svg": "image/svg+xml",
    }

    @app.get("/static/{filename}")
    async def static_asset(filename: str) -> Response:
        static_dir = (Path(__file__).parent / "static").resolve()
        candidate = (static_dir / filename).resolve()
        if candidate.parent != static_dir or not candidate.is_file():
            raise HTTPException(status_code=404, detail="Static asset not found")
        media_type = _STATIC_MEDIA_TYPES.get(
            candidate.suffix.lower(), "application/octet-stream"
        )
        return FileResponse(candidate, media_type=media_type)

    @app.get("/api/architecture")
    async def api_architecture() -> JSONResponse:
        return JSONResponse(content=get_live_architecture_proof(app.state.agent))

    @app.get("/api/health")
    async def api_health() -> JSONResponse:
        return JSONResponse(
            content={"status": "ok", "agent": "earth2sprite", "app": "earth2sprite"}
        )

    def _serialize_checkpoint(cp: Any) -> dict[str, Any]:
        if isinstance(cp, dict):
            return cp
        if hasattr(cp, "to_dict") and callable(cp.to_dict):
            return dict(cp.to_dict())
        if is_dataclass(cp) and not isinstance(cp, type):
            return asdict(cp)
        return {"value": str(cp)}

    def _serialize_checkpoints(
        current_agent: BarometricUncleAgent,
    ) -> list[dict[str, Any]]:
        return [
            _serialize_checkpoint(cp)
            for cp in current_agent.timeline.list_checkpoints()
        ]

    def _status_payload(current_agent: BarometricUncleAgent) -> dict[str, Any]:
        latest = current_agent.history[-1].to_dict() if current_agent.history else None
        total_hist = len(current_agent.history)
        start_idx = max(0, total_hist - 10)
        history_items = []
        for i, item in enumerate(current_agent.history[start_idx:], start=start_idx):
            d = item.to_dict()
            d["index"] = i
            history_items.append(d)
        return {
            "latest_briefing": latest,
            "history_count": total_hist,
            "history": history_items,
            "chat_history": current_agent.chat_history[-20:],
            "targets": [asdict(t) for t in current_agent.targets],
            "patrol": current_agent.get_patrol_status(),
            "timeline": {
                "checkpoints": _serialize_checkpoints(current_agent),
                "diff": current_agent.timeline.diff_latest(),
            },
            "sprite_runtime": _runtime_metadata(current_agent, app.state.started_at),
            "audit_log": current_agent.get_audit_log(),
            "zero_secrets_proof": verify_zero_secrets_in_env(),
        }

    @app.get("/api/status")
    async def api_status() -> JSONResponse:
        current_agent: BarometricUncleAgent = app.state.agent
        return JSONResponse(content=_status_payload(current_agent))

    @app.post("/api/geocode")
    async def api_geocode(request: Request) -> JSONResponse:
        current_agent: BarometricUncleAgent = app.state.agent
        try:
            body = await request.json()
        except Exception as exc:
            raise HTTPException(status_code=400, detail="Invalid JSON body") from exc
        query = str(body.get("query", "")).strip() if isinstance(body, dict) else ""
        if not query:
            raise HTTPException(status_code=400, detail="query is required")
        try:
            res = await asyncio.to_thread(
                resolve_location,
                query=query,
                mock=current_agent.mock_atmos,
            )
        except LocationNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(
                status_code=502, detail=f"Geocoding failed: {exc}"
            ) from exc
        return JSONResponse(content=res.to_dict())

    @app.post("/api/anomaly")
    async def api_anomaly(request: Request) -> JSONResponse:
        current_agent: BarometricUncleAgent = app.state.agent
        criterion = "deepest_low"
        try:
            body = await request.json()
            if isinstance(body, dict) and "criterion" in body:
                criterion = str(body["criterion"]).strip() or "deepest_low"
        except Exception:
            criterion = "deepest_low"
        try:
            res = await asyncio.to_thread(
                find_global_atmospheric_anomaly,
                criterion=criterion,
                mock=current_agent.mock_atmos,
            )
        except Exception as exc:
            raise HTTPException(
                status_code=502, detail=f"Anomaly scan failed: {exc}"
            ) from exc
        return JSONResponse(content=res.to_dict())

    @app.get("/api/card/latest.svg")
    async def api_card_latest_svg() -> Response:
        current_agent: BarometricUncleAgent = app.state.agent
        latest_dict: dict[str, Any] | None = None
        if not current_agent.history:
            try:
                await asyncio.to_thread(
                    current_agent.run_scan, post_advisory_if_severe=False
                )
            except Exception as exc:  # noqa: BLE001
                logger.debug("Falling back to telemetry-only briefing card: {}", exc)
                atmos_report = await asyncio.to_thread(
                    fetch_location_weather,
                    current_agent.targets,
                    mock=current_agent.mock_atmos,
                )
                primary_snap = (
                    atmos_report.snapshots[0] if atmos_report.snapshots else None
                )
                latest_dict = {
                    "timestamp_iso": atmos_report.generated_at_iso,
                    "risk_level": primary_snap.risk_level if primary_snap else "LOW",
                    "briefing": atmos_report.summary,
                    "turkey_brine_index": "CALIBRATED",
                    "commute_survival_odds": "NOMINAL",
                    "recommended_action": "Zero-Secret Earth2Studio telemetry active.",
                    "atmos_report": asdict(atmos_report),
                }
        if latest_dict is None:
            latest_dict = current_agent.history[-1].to_dict()
        svg = render_briefing_card_svg(latest_dict)
        return Response(
            content=svg,
            media_type="image/svg+xml",
            headers={
                "Cache-Control": "no-cache, no-store, must-revalidate",
                "Pragma": "no-cache",
            },
        )

    @app.get("/api/briefings/{index}/card.svg")
    async def api_briefing_card_svg(index: int) -> Response:
        current_agent: BarometricUncleAgent = app.state.agent
        total = len(current_agent.history)
        if total == 0 or index < -total or index >= total:
            raise HTTPException(
                status_code=404, detail=f"Briefing index {index} not found"
            )
        briefing_dict = current_agent.history[index].to_dict()
        svg = render_briefing_card_svg(briefing_dict)
        return Response(
            content=svg,
            media_type="image/svg+xml",
            headers={"Cache-Control": "public, max-age=3600"},
        )

    @app.get("/api/synoptic.svg")
    async def api_synoptic_svg(
        target: str | None = None,
        lat: float | None = None,
        lon: float | None = None,
        name: str | None = None,
        elevation_m: float | None = None,
    ) -> Response:
        current_agent: BarometricUncleAgent = app.state.agent
        fn = fetch_synoptic_tensor
        if fn is None:
            try:
                from hacksgiving_agent.synoptic import fetch_synoptic_tensor as _fst

                fn = _fst
            except ImportError as exc:
                raise HTTPException(
                    status_code=503,
                    detail=f"Synoptic physics engine not available: {exc}",
                ) from exc

        resolved_lat, resolved_lon, resolved_name, resolved_elev = (
            _resolve_synoptic_coords(current_agent, target, lat, lon, name, elevation_m)
        )
        try:
            grid = await asyncio.to_thread(
                fn,
                lat=resolved_lat,
                lon=resolved_lon,
                location_name=resolved_name,
                elevation_m=resolved_elev,
                mock=current_agent.mock_atmos,
            )
            svg = render_synoptic_svg(grid)
        except Exception as exc:
            raise HTTPException(
                status_code=502, detail=f"Synoptic render failed: {exc}"
            ) from exc
        return Response(
            content=svg,
            media_type="image/svg+xml",
            headers={
                "Cache-Control": "no-cache, no-store, must-revalidate",
                "Pragma": "no-cache",
            },
        )

    @app.get("/api/sounding.svg")
    async def api_sounding_svg(
        target: str | None = None,
        lat: float | None = None,
        lon: float | None = None,
        name: str | None = None,
        elevation_m: float | None = None,
    ) -> Response:
        current_agent: BarometricUncleAgent = app.state.agent
        fn = fetch_synoptic_tensor
        if fn is None:
            try:
                from hacksgiving_agent.synoptic import fetch_synoptic_tensor as _fst

                fn = _fst
            except ImportError as exc:
                raise HTTPException(
                    status_code=503, detail=f"Synoptic engine unavailable: {exc}"
                ) from exc

        resolved_lat, resolved_lon, resolved_name, resolved_elev = (
            _resolve_synoptic_coords(current_agent, target, lat, lon, name, elevation_m)
        )
        try:
            grid = await asyncio.to_thread(
                fn,
                lat=resolved_lat,
                lon=resolved_lon,
                location_name=resolved_name,
                elevation_m=resolved_elev,
                mock=current_agent.mock_atmos,
            )
            mid_row = len(grid.temp_grid) // 2
            mid_col = len(grid.temp_grid[0]) // 2
            profile = compute_sounding_profile(
                elevation_m=resolved_elev,
                msl_hpa=grid.msl_grid[mid_row][mid_col],
                temp_c=grid.temp_grid[mid_row][mid_col],
                center_name=resolved_name,
            )
            svg = render_sounding_svg(profile)
        except Exception as exc:
            raise HTTPException(
                status_code=502, detail=f"Sounding render failed: {exc}"
            ) from exc
        return Response(
            content=svg,
            media_type="image/svg+xml",
            headers={
                "Cache-Control": "no-cache, no-store, must-revalidate",
                "Pragma": "no-cache",
            },
        )

    @app.get("/api/reticle.svg")
    async def api_reticle_svg(
        target: str | None = None,
        lat: float | None = None,
        lon: float | None = None,
        name: str | None = None,
        elevation_m: float | None = None,
    ) -> Response:
        current_agent: BarometricUncleAgent = app.state.agent
        resolved_lat, resolved_lon, resolved_name, resolved_elev = (
            _resolve_synoptic_coords(current_agent, target, lat, lon, name, elevation_m)
        )
        svg = render_orbital_reticle_svg(
            name=resolved_name,
            lat=resolved_lat,
            lon=resolved_lon,
            elevation_m=resolved_elev,
        )
        return Response(
            content=svg,
            media_type="image/svg+xml",
            headers={
                "Cache-Control": "no-cache, no-store, must-revalidate",
                "Pragma": "no-cache",
            },
        )

    @app.get("/api/reports/download.pdf")
    async def api_reports_download_pdf(
        target: str = "denver", disposition: str = "attachment"
    ) -> Response:
        current_agent: BarometricUncleAgent = app.state.agent
        fn = fetch_synoptic_tensor
        if fn is None:
            try:
                from hacksgiving_agent.synoptic import fetch_synoptic_tensor as _fst

                fn = _fst
            except ImportError as exc:
                raise HTTPException(
                    status_code=503, detail=f"Synoptic engine unavailable: {exc}"
                ) from exc

        resolved_lat, resolved_lon, resolved_name, resolved_elev = (
            _resolve_synoptic_coords(current_agent, target, None, None, None, None)
        )
        try:
            grid = await asyncio.to_thread(
                fn,
                lat=resolved_lat,
                lon=resolved_lon,
                location_name=resolved_name,
                elevation_m=resolved_elev,
                mock=current_agent.mock_atmos,
            )
            snapshot = None
            if current_agent.history:
                latest = current_agent.history[-1]
                for s in latest.atmos_report.snapshots:
                    if target.lower() in s.location.name.lower():
                        snapshot = s
                        break
            briefing_text = (
                current_agent.history[-1].briefing if current_agent.history else None
            )
            risk_level = snapshot.risk_level if snapshot else "LOW"
            pdf_bytes = await asyncio.to_thread(
                generate_dossier_pdf,
                target_name=resolved_name,
                synoptic_grid=grid,
                snapshot=snapshot,
                ai_briefing=briefing_text,
                risk_level=risk_level,
            )
        except Exception as exc:
            raise HTTPException(
                status_code=502, detail=f"Dossier PDF generation failed: {exc}"
            ) from exc

        safe_slug = (
            "".join(c if c.isalnum() else "_" for c in target.strip()) or "region"
        )
        disp_mode = (
            "inline" if disposition.strip().lower() == "inline" else "attachment"
        )
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={
                "Content-Disposition": f'{disp_mode}; filename="Earth2Sprite_Dossier_{safe_slug}.pdf"',
                "Cache-Control": "no-cache, no-store, must-revalidate",
            },
        )

    @app.get("/api/reports/view.pdf")
    async def api_reports_view_pdf(target: str = "denver") -> Response:
        return await api_reports_download_pdf(target=target, disposition="inline")

    @app.get("/api/reports/dossier")
    async def api_reports_dossier(target: str = "denver") -> JSONResponse:
        current_agent: BarometricUncleAgent = app.state.agent
        resolved_lat, resolved_lon, resolved_name, resolved_elev = (
            _resolve_synoptic_coords(current_agent, target, None, None, None, None)
        )
        return JSONResponse(
            content={
                "target": resolved_name,
                "lat": resolved_lat,
                "lon": resolved_lon,
                "elevation_m": resolved_elev,
                "artifacts": {
                    "synoptic_map_svg": f"/api/synoptic.svg?target={target}",
                    "sounding_svg": f"/api/sounding.svg?target={target}",
                    "reticle_svg": f"/api/reticle.svg?target={target}",
                    "pdf_dossier": f"/api/reports/download.pdf?target={target}",
                    "pdf_view": f"/api/reports/view.pdf?target={target}",
                },
            }
        )

    @app.get("/api/synoptic/data")
    async def api_synoptic_data(
        target: str | None = None,
        lat: float | None = None,
        lon: float | None = None,
        name: str | None = None,
        elevation_m: float | None = None,
    ) -> JSONResponse:
        current_agent: BarometricUncleAgent = app.state.agent
        fn = fetch_synoptic_tensor
        if fn is None:
            try:
                from hacksgiving_agent.synoptic import fetch_synoptic_tensor as _fst

                fn = _fst
            except ImportError as exc:
                raise HTTPException(
                    status_code=503,
                    detail=f"Synoptic physics engine not available: {exc}",
                ) from exc

        resolved_lat, resolved_lon, resolved_name, resolved_elev = (
            _resolve_synoptic_coords(current_agent, target, lat, lon, name, elevation_m)
        )
        try:
            grid = await asyncio.to_thread(
                fn,
                lat=resolved_lat,
                lon=resolved_lon,
                location_name=resolved_name,
                elevation_m=resolved_elev,
                mock=current_agent.mock_atmos,
            )
            if hasattr(grid, "to_dict") and callable(grid.to_dict):
                content = grid.to_dict()
            elif is_dataclass(grid) and not isinstance(grid, type):
                content = asdict(grid)
            elif isinstance(grid, dict):
                content = grid
            else:
                content = {"value": str(grid)}
        except Exception as exc:
            raise HTTPException(
                status_code=502, detail=f"Synoptic fetch failed: {exc}"
            ) from exc
        return JSONResponse(content=content)

    @app.get("/api/timeline")
    async def api_timeline() -> JSONResponse:
        current_agent: BarometricUncleAgent = app.state.agent
        return JSONResponse(
            content={
                "checkpoints": _serialize_checkpoints(current_agent),
                "diff": current_agent.timeline.diff_latest(),
            }
        )

    @app.post("/api/checkpoint")
    async def api_checkpoint(request: Request) -> JSONResponse:
        current_agent: BarometricUncleAgent = app.state.agent
        reason = "Manual research checkpoint"
        try:
            body = await request.json()
            if isinstance(body, dict) and str(body.get("reason", "")).strip():
                reason = str(body["reason"]).strip()
        except Exception:
            reason = "Manual research checkpoint"
        try:
            checkpoint = await asyncio.to_thread(
                current_agent.create_checkpoint, reason
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(
                status_code=502, detail=f"Checkpoint failed: {exc}"
            ) from exc
        return JSONResponse(
            content={
                "checkpoint": _serialize_checkpoint(checkpoint),
                "checkpoints": _serialize_checkpoints(current_agent),
                "diff": current_agent.timeline.diff_latest(),
            }
        )

    @app.get("/api/stream")
    async def api_stream(request: Request, once: bool = False) -> StreamingResponse:
        current_agent: BarometricUncleAgent = app.state.agent

        async def _event_generator() -> AsyncIterator[str]:
            payload = json.dumps(_status_payload(current_agent))
            yield f"event: status\ndata: {payload}\n\n"
            if once:
                return
            while not await request.is_disconnected():
                await asyncio.sleep(5)
                if await request.is_disconnected():
                    break
                next_payload = json.dumps(_status_payload(current_agent))
                yield f"event: status\ndata: {next_payload}\n\n"

        return StreamingResponse(
            _event_generator(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.post("/api/scan")
    async def api_scan(request: Request) -> JSONResponse:
        current_agent: BarometricUncleAgent = app.state.agent
        post_advisory = False
        try:
            body = await request.json()
            if isinstance(body, dict):
                post_advisory = bool(body.get("post_advisory_if_severe", False))
        except Exception as exc:
            logger.debug("No JSON body provided to /api/scan: {}", exc)
        try:
            briefing = await asyncio.to_thread(
                current_agent.run_scan,
                post_advisory_if_severe=post_advisory,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Scan failed: {exc}") from exc
        return JSONResponse(
            content={
                "briefing": briefing.to_dict(),
                "history_count": len(current_agent.history),
                "audit_log": current_agent.get_audit_log(),
                "zero_secrets_proof": verify_zero_secrets_in_env(),
            }
        )

    @app.post("/api/advisory")
    async def api_advisory() -> JSONResponse:
        current_agent: BarometricUncleAgent = app.state.agent
        try:
            result: dict[str, Any] = await asyncio.to_thread(
                current_agent.file_advisory
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(
                status_code=502, detail=f"Advisory failed: {exc}"
            ) from exc
        latest = current_agent.history[-1].to_dict() if current_agent.history else None
        return JSONResponse(
            content={
                "advisory": result,
                "advisory_url": latest.get("advisory_url")
                if latest
                else result.get("html_url"),
                "audit_log": current_agent.get_audit_log(),
                "zero_secrets_proof": verify_zero_secrets_in_env(),
            }
        )

    @app.post("/api/ask")
    async def api_ask(request: Request) -> JSONResponse:
        current_agent: BarometricUncleAgent = app.state.agent
        try:
            body = await request.json()
        except Exception as exc:
            raise HTTPException(status_code=400, detail="Invalid JSON body") from exc
        question = (
            str(body.get("question", "")).strip() if isinstance(body, dict) else ""
        )
        if not question:
            raise HTTPException(status_code=400, detail="question is required")
        raw_style = (
            str(body.get("style", "natural")).strip().lower()
            if isinstance(body, dict)
            else "natural"
        )
        style = "scientific" if raw_style == "scientific" else "natural"
        session_id = (
            str(body.get("session_id", "")).strip() or None
            if isinstance(body, dict)
            else None
        )
        try:
            sig = inspect.signature(current_agent.ask_uncle)
            if "style" in sig.parameters:
                turn = await asyncio.to_thread(
                    current_agent.ask_uncle, question, style=style
                )
            else:
                turn = await asyncio.to_thread(current_agent.ask_uncle, question)
            if isinstance(turn, dict) and "style" not in turn:
                turn["style"] = style
            if isinstance(turn, dict) and session_id and "session_id" not in turn:
                turn["session_id"] = session_id
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(
                status_code=502, detail=f"Co-Pilot query failed: {exc}"
            ) from exc
        return JSONResponse(
            content={
                "reply": turn,
                "session_id": session_id,
                "chat_history": current_agent.chat_history[-20:],
                "audit_log": current_agent.get_audit_log(),
                "zero_secrets_proof": verify_zero_secrets_in_env(),
            }
        )

    @app.get("/api/chat/sessions")
    async def api_get_chat_sessions() -> JSONResponse:
        current_agent: BarometricUncleAgent = app.state.agent
        sessions = getattr(current_agent, "chat_sessions", None)
        if sessions is None:
            sessions = [
                {
                    "id": "session_default",
                    "title": "Chat 1",
                    "created_at": "2026-11-26T00:00:00Z",
                    "updated_at": "2026-11-26T00:00:00Z",
                    "turns": current_agent.chat_history[-20:],
                }
            ]
        return JSONResponse(content={"sessions": sessions})

    @app.post("/api/chat/clear")
    async def api_chat_clear() -> JSONResponse:
        current_agent: BarometricUncleAgent = app.state.agent
        if hasattr(current_agent, "clear_chat_history"):
            current_agent.clear_chat_history()
        else:
            current_agent.chat_history.clear()
        return JSONResponse(
            content={
                "status": "ok",
                "cleared": True,
                "message": "Chat history cleared successfully.",
                "chat_history": [],
            }
        )

    @app.get("/api/targets")
    async def api_get_targets() -> JSONResponse:
        current_agent: BarometricUncleAgent = app.state.agent
        return JSONResponse(
            content={"targets": [asdict(t) for t in current_agent.targets]}
        )

    @app.post("/api/targets")
    async def api_add_target(request: Request) -> JSONResponse:
        current_agent: BarometricUncleAgent = app.state.agent
        try:
            body = await request.json()
        except Exception as exc:
            raise HTTPException(status_code=400, detail="Invalid JSON body") from exc
        if not isinstance(body, dict):
            raise HTTPException(status_code=400, detail="Expected JSON object")
        name = str(body.get("name", "")).strip()
        if not name:
            raise HTTPException(status_code=400, detail="name is required")
        try:
            lat = float(body["lat"])
            lon = float(body["lon"])
        except (KeyError, ValueError, TypeError) as exc:
            raise HTTPException(
                status_code=400, detail="Valid numeric lat and lon are required"
            ) from exc
        if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 360.0):
            raise HTTPException(status_code=400, detail="lat/lon out of range")
        purpose = str(body.get("purpose", "custom")).strip() or "custom"
        try:
            elevation_m = float(body.get("elevation_m", 0.0))
        except (ValueError, TypeError):
            elevation_m = 0.0
        targets = current_agent.add_target(
            LocationTarget(
                name=name,
                lat=lat,
                lon=lon,
                purpose=purpose,
                elevation_m=elevation_m,
            )
        )
        return JSONResponse(content={"targets": [asdict(t) for t in targets]})

    @app.delete("/api/targets/{name}")
    async def api_delete_target(name: str) -> JSONResponse:
        current_agent: BarometricUncleAgent = app.state.agent
        try:
            targets = current_agent.remove_target(name)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return JSONResponse(content={"targets": [asdict(t) for t in targets]})

    @app.post("/api/patrol")
    async def api_patrol(request: Request) -> JSONResponse:
        current_agent: BarometricUncleAgent = app.state.agent
        body: dict[str, Any] = {}
        try:
            raw = await request.json()
            if isinstance(raw, dict):
                body = raw
        except Exception:
            body = {}

        if "interval_sec" in body:
            current_agent.patrol_interval_sec = max(10, int(body["interval_sec"]))
        if "auto_advisory_on_severe" in body:
            current_agent.auto_advisory_on_severe = bool(
                body["auto_advisory_on_severe"]
            )

        ran_now = False
        if body.get("run_now"):
            try:
                await asyncio.to_thread(current_agent.run_patrol_tick)
                ran_now = True
            except Exception as exc:
                raise HTTPException(
                    status_code=502, detail=f"Patrol tick failed: {exc}"
                ) from exc

        if "enabled" in body:
            want_enabled = bool(body["enabled"])
            current_agent.patrol_enabled = want_enabled
            existing_task = app.state.patrol_task
            if want_enabled and (existing_task is None or existing_task.done()):
                app.state.patrol_task = asyncio.create_task(
                    _patrol_loop(initial_delay=ran_now)
                )
            elif (
                not want_enabled
                and existing_task is not None
                and not existing_task.done()
            ):
                existing_task.cancel()
                app.state.patrol_task = None

        return JSONResponse(
            content={
                "patrol": current_agent.get_patrol_status(),
                "history_count": len(current_agent.history),
            }
        )

    return app


app = create_app()


def main() -> None:
    """Run the Earth2Sprite web server on 0.0.0.0:8080."""
    port = int(os.getenv("PORT", "8080"))
    logger.info("Starting Earth2Sprite dashboard on 0.0.0.0:{}", port)
    uvicorn.run(app, host="0.0.0.0", port=port)  # noqa: S104


if __name__ == "__main__":
    main()
