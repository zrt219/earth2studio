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

"""Unit tests for BunkerTimeline and shareable SVG telemetry cards."""

from __future__ import annotations

import subprocess
import threading
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from hacksgiving_agent.cards import render_briefing_card_svg
from hacksgiving_agent.timeline import BunkerTimeline, CheckpointRecord


def _sample_briefing(**overrides: Any) -> dict[str, Any]:
    """Build a realistic UncleBriefing dictionary for SVG card tests."""
    base: dict[str, Any] = {
        "timestamp_iso": "2026-11-26T15:30:00+00:00",
        "briefing": (
            "Barometer plunged 9.4 hPa in six hours! Lock the storm shutters, "
            "move the turkey brine inside, and keep the generator primed."
        ),
        "turkey_brine_index": "OPTIMAL (2.8C natural porch brine)",
        "commute_survival_odds": "58% - Black ice along I-95 corridor",
        "recommended_action": "Checkpoint Sprite and shelter in place.",
        "checkpoint_recommended": True,
        "atmos_report": {
            "generated_at_iso": "2026-11-26T15:30:00+00:00",
            "source_name": "synthetic_fallback",
            "max_risk_score": 78.5,
            "summary": "Severe barometric drop detected.",
            "snapshots": [
                {
                    "location": {
                        "name": "Grandma's Bunker (Minneapolis)",
                        "lat": 44.9778,
                        "lon": -93.2650,
                        "purpose": "family_hq",
                    },
                    "timestamp_iso": "2026-11-26T15:30:00+00:00",
                    "temp_c": -4.2,
                    "feels_like_c": -12.6,
                    "wind_mps": 14.5,
                    "msl_hpa": 988.4,
                    "pressure_delta_hpa": -9.4,
                    "precip_mm": 6.2,
                    "risk_score": 78.5,
                    "risk_level": "SEVERE",
                    "omen": "Rapid cyclogenesis incoming",
                    "pressure_series_hpa": [1004.0, 1001.2, 997.8, 993.1, 988.4],
                    "bomb_cyclone_watch": True,
                    "deep_fryer_hazard": "ABORT OUTDOOR FRYER",
                }
            ],
        },
        "github_context": [],
    }
    base.update(overrides)
    return base


def test_timeline_persistence_and_reload(tmp_path: Path) -> None:
    """Checkpoints persist to timeline.jsonl and reload cleanly across instances."""
    timeline = BunkerTimeline(state_dir=tmp_path)
    assert timeline.list_checkpoints() == []

    rec1 = timeline.create_checkpoint(
        reason="Initial bunker scan",
        max_risk_score=18.2,
        risk_level="LOW",
    )
    assert isinstance(rec1, CheckpointRecord)
    assert rec1.checkpoint_id.startswith("bunker-chk-")
    assert rec1.source == "local_sim"
    assert rec1.risk_level == "LOW"
    assert (tmp_path / "timeline.jsonl").exists()

    rec2 = timeline.create_checkpoint(
        reason="Barometric drop detected",
        max_risk_score=84.7,
        risk_level="BUNKER",
    )

    reloaded = BunkerTimeline(state_dir=tmp_path)
    records = reloaded.list_checkpoints()
    assert len(records) == 2
    assert records[0].checkpoint_id == rec1.checkpoint_id
    assert records[1].checkpoint_id == rec2.checkpoint_id
    assert records[1].max_risk_score == 84.7
    assert records[1].risk_level == "BUNKER"


def test_timeline_diff_latest(tmp_path: Path) -> None:
    """diff_latest returns unavailable for <2 checkpoints and accurate deltas for >=2."""
    timeline = BunkerTimeline(state_dir=tmp_path)
    assert timeline.diff_latest() == {"available": False}

    timeline.create_checkpoint("Scan 1", max_risk_score=22.5, risk_level="LOW")
    assert timeline.diff_latest() == {"available": False}

    timeline.create_checkpoint("Scan 2", max_risk_score=65.0, risk_level="SEVERE")
    diff = timeline.diff_latest()
    assert diff["available"] is True
    assert diff["previous_risk_score"] == 22.5
    assert diff["current_risk_score"] == 65.0
    assert diff["risk_score_delta"] == 42.5
    assert diff["previous_risk_level"] == "LOW"
    assert diff["current_risk_level"] == "SEVERE"
    assert diff["risk_level_transition"] == "LOW -> SEVERE"
    assert diff["escalated"] is True


def test_timeline_sprite_cli_success_and_fallback(tmp_path: Path) -> None:
    """use_sprite_cli uses sprite CLI when available and falls back cleanly on failure."""
    timeline = BunkerTimeline(state_dir=tmp_path)

    fake_ok = subprocess.CompletedProcess(
        args=["sprite", "checkpoint", "create"],
        returncode=0,
        stdout="Created checkpoint chk_sprite_9000iq\n",
        stderr="",
    )
    with (
        patch("hacksgiving_agent.timeline.shutil.which", return_value="/usr/local/bin/sprite"),
        patch("hacksgiving_agent.timeline.subprocess.run", return_value=fake_ok),
    ):
        rec = timeline.create_checkpoint(
            reason="Sprite CLI snapshot",
            max_risk_score=51.0,
            risk_level="ELEVATED",
            use_sprite_cli=True,
        )
    assert rec.source == "sprite_cli"
    assert rec.checkpoint_id == "chk_sprite_9000iq"

    with patch("hacksgiving_agent.timeline.shutil.which", return_value=None):
        rec_fallback = timeline.create_checkpoint(
            reason="Missing sprite binary",
            max_risk_score=10.0,
            risk_level="LOW",
            use_sprite_cli=True,
        )
    assert rec_fallback.source == "local_sim"
    assert rec_fallback.checkpoint_id.startswith("bunker-chk-")


def test_timeline_thread_safety(tmp_path: Path) -> None:
    """Concurrent checkpoint writes do not corrupt timeline.jsonl."""
    timeline = BunkerTimeline(state_dir=tmp_path)
    errors: list[Exception] = []

    def worker(idx: int) -> None:
        try:
            timeline.create_checkpoint(
                reason=f"Concurrent scan {idx}",
                max_risk_score=float(idx),
                risk_level="ELEVATED",
            )
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(12)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert not errors
    assert len(timeline.list_checkpoints()) == 12


@pytest.mark.parametrize("risk_level", ["LOW", "ELEVATED", "SEVERE", "BUNKER"])
def test_render_briefing_card_svg_valid_xml_and_fields(risk_level: str) -> None:
    """Rendered SVG is valid 800x420 XML containing all required telemetry sections."""
    briefing = _sample_briefing()
    briefing["atmos_report"]["snapshots"][0]["risk_level"] = risk_level

    svg = render_briefing_card_svg(briefing)
    root = ET.fromstring(svg)  # noqa: S314  # noqa: S314

    assert root.tag == "{http://www.w3.org/2000/svg}svg"
    assert root.attrib["width"] == "800"
    assert root.attrib["height"] == "420"

    assert "BAROMETRIC UNCLE // FLY.IO SPRITE" in svg
    assert risk_level in svg
    assert "ABORT OUTDOOR FRYER" in svg
    assert "ACTIVE" in svg
    assert "OPTIMAL (2.8C natural porch brine)" in svg
    assert "58% - Black ice along I-95 corridor" in svg
    assert "ZERO SECRETS IN ENV" in svg


def test_render_briefing_card_high_altitude_and_font_scaling() -> None:
    """High altitude (>300m) briefings show SFC pressure, boiling point, and scaled fonts."""
    briefing = _sample_briefing()
    briefing["atmos_report"]["snapshots"][0]["location"]["elevation_m"] = 1609.0
    briefing["atmos_report"]["snapshots"][0]["location"]["name"] = "Denver Front Range"
    briefing["atmos_report"]["snapshots"][0]["surface_pressure_hpa"] = 835.2
    briefing["atmos_report"]["snapshots"][0]["boiling_point_c"] = 94.7

    svg = render_briefing_card_svg(briefing)
    root = ET.fromstring(svg)  # noqa: S314
    assert root.tag.endswith("svg")
    assert "SFC 835.2 hPa" in svg
    assert "BOIL 94.7°C" in svg
    assert 'font-size="9.5"' in svg


def test_render_briefing_card_svg_sparkline_points() -> None:
    """Sparkline polyline renders one coordinate pair per pressure reading."""
    briefing = _sample_briefing()
    svg = render_briefing_card_svg(briefing)
    root = ET.fromstring(svg)  # noqa: S314  # noqa: S314

    ns = {"svg": "http://www.w3.org/2000/svg"}
    polyline = root.find(".//svg:polyline", ns)
    assert polyline is not None
    points = polyline.attrib["points"].split()
    assert len(points) == 5
    for pt in points:
        x_str, y_str = pt.split(",")
        float(x_str)
        float(y_str)

    # Empty series still produces valid fallback polyline
    briefing["atmos_report"]["snapshots"][0]["pressure_series_hpa"] = []
    svg_empty = render_briefing_card_svg(briefing)
    root_empty = ET.fromstring(svg_empty)  # noqa: S314
    polyline_empty = root_empty.find(".//svg:polyline", ns)
    assert polyline_empty is not None
    assert len(polyline_empty.attrib["points"].split()) == 2


def test_render_briefing_card_svg_xml_escaping() -> None:
    """Special XML/HTML characters are escaped so the SVG remains well-formed."""
    briefing = _sample_briefing(
        briefing='Uncle says <script>alert("boom")</script> & pressure < 980 hPa!',
        turkey_brine_index="BRINE < 0C & 'FROZEN'",
        commute_survival_odds='12% "ICE" & <SLEET>',
    )
    svg = render_briefing_card_svg(briefing)

    # Must parse cleanly without XML syntax errors
    root = ET.fromstring(svg)  # noqa: S314
    assert root.tag.endswith("svg")
    assert "<script>" not in svg
    assert "&lt;script&gt;" in svg
    assert "&amp;" in svg
