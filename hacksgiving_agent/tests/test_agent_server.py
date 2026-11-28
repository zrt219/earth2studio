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

"""Integration tests for BarometricUncleAgent and the FastAPI Barometric Bunker server."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from hacksgiving_agent.agent import BarometricUncleAgent, UncleBriefing
from hacksgiving_agent.atmos import LocationTarget
from hacksgiving_agent.connectors import GatewayConfig
from hacksgiving_agent.server import create_app


def _make_mock_agent(tmp_path: Path) -> BarometricUncleAgent:
    config = GatewayConfig(
        llm_connection_id="openrouter-test",
        github_connection_id="github-test",
        github_repo="owner/barometric-bunker",
        mock_mode=True,
    )
    targets = [
        LocationTarget(name="Test Bunker", lat=44.98, lon=-93.26, purpose="family_hq"),
        LocationTarget(name="Test Highway", lat=42.36, lon=-71.06, purpose="commute"),
    ]
    return BarometricUncleAgent(
        config=config,
        targets=targets,
        state_dir=tmp_path,
        mock_atmos=True,
    )


def test_agent_run_scan_and_persistence(tmp_path: Path) -> None:
    """Agent run_scan produces an UncleBriefing and persists it to JSONL."""
    agent = _make_mock_agent(tmp_path)
    briefing = agent.run_scan(post_advisory_if_severe=False)

    assert isinstance(briefing, UncleBriefing)
    assert briefing.briefing
    assert briefing.turkey_brine_index
    assert briefing.commute_survival_odds
    assert briefing.recommended_action
    assert len(briefing.atmos_report.snapshots) == 2
    assert len(agent.history) == 1

    jsonl_path = tmp_path / "briefings.jsonl"
    assert jsonl_path.exists()

    reloaded = _make_mock_agent(tmp_path)
    assert len(reloaded.history) == 1
    assert reloaded.history[0].timestamp_iso == briefing.timestamp_iso
    assert reloaded.history[0].briefing == briefing.briefing


def test_agent_file_advisory(tmp_path: Path) -> None:
    """Agent file_advisory creates a mock GitHub issue and attaches advisory_url."""
    agent = _make_mock_agent(tmp_path)
    briefing = agent.run_scan(post_advisory_if_severe=False)
    result = agent.file_advisory(briefing)

    assert isinstance(result, dict)
    assert briefing.advisory_url is not None
    assert "github" in briefing.advisory_url.lower() or "http" in briefing.advisory_url.lower()


def test_server_dashboard_and_api_endpoints(tmp_path: Path) -> None:
    """FastAPI dashboard and /api/* endpoints work end-to-end in mock mode."""
    agent = _make_mock_agent(tmp_path)
    app = create_app(agent=agent)
    client = TestClient(app)

    home_resp = client.get("/")
    assert home_resp.status_code == 200
    assert "Barometric Bunker" in home_resp.text
    assert "Run Atmospheric Scan" in home_resp.text
    assert "File GitHub Advisory" in home_resp.text
    assert "ZERO-SECRET ENV" in home_resp.text

    status_before = client.get("/api/status")
    assert status_before.status_code == 200
    status_data = status_before.json()
    assert status_data["history_count"] == 0
    assert status_data["latest_briefing"] is None
    assert "zero_secrets_proof" in status_data

    scan_resp = client.post("/api/scan")
    assert scan_resp.status_code == 200
    scan_data = scan_resp.json()
    assert scan_data["history_count"] == 1
    assert scan_data["briefing"]["briefing"]
    assert len(scan_data["audit_log"]) >= 1
    assert all(entry["auth_headers_sent"] is False for entry in scan_data["audit_log"])

    adv_resp = client.post("/api/advisory")
    assert adv_resp.status_code == 200
    adv_data = adv_resp.json()
    assert adv_data["advisory"]
    assert adv_data["advisory_url"]

    status_after = client.get("/api/status")
    assert status_after.status_code == 200
    after_data = status_after.json()
    assert after_data["history_count"] == 1
    assert after_data["latest_briefing"]["advisory_url"] == adv_data["advisory_url"]


def test_agent_ask_uncle_and_target_persistence(tmp_path: Path) -> None:
    """Bunker Radio ask_uncle and custom targets persist across agent reloads."""
    agent = _make_mock_agent(tmp_path)
    turn = agent.ask_uncle("Can I deep-fry a 16lb turkey outside?")
    assert turn["question"] == "Can I deep-fry a 16lb turkey outside?"
    assert turn["answer"]
    assert turn["verdict"]
    assert len(agent.chat_history) == 1

    agent.add_target(LocationTarget(name="Seattle", lat=47.62, lon=-122.35, purpose="family"))
    assert any(t.name == "Seattle" for t in agent.targets)

    reloaded = BarometricUncleAgent(
        config=agent.config,
        state_dir=tmp_path,
        mock_atmos=True,
    )
    assert len(reloaded.chat_history) == 1
    assert any(t.name == "Seattle" for t in reloaded.targets)


def test_server_ask_targets_patrol_and_health_endpoints(tmp_path: Path) -> None:
    """New v2 endpoints (/api/health, /api/ask, /api/targets, /api/patrol) work end-to-end."""
    agent = _make_mock_agent(tmp_path)
    app = create_app(agent=agent)
    client = TestClient(app)

    assert client.get("/api/health").json()["status"] == "ok"

    home = client.get("/")
    assert "Bunker Radio" in home.text
    assert "Monitored Watchlist Targets" in home.text

    bad_ask = client.post("/api/ask", json={"question": "   "})
    assert bad_ask.status_code == 400

    ask_resp = client.post("/api/ask", json={"question": "Should I checkpoint the Sprite?"})
    assert ask_resp.status_code == 200
    ask_data = ask_resp.json()
    assert ask_data["reply"]["answer"]
    assert isinstance(ask_data["reply"]["tools_used"], list)
    assert len(ask_data["chat_history"]) == 1

    add_resp = client.post(
        "/api/targets",
        json={"name": "Austin", "lat": 30.27, "lon": -97.74, "purpose": "bbq"},
    )
    assert add_resp.status_code == 200
    assert len(add_resp.json()["targets"]) == 3

    bad_tgt = client.post("/api/targets", json={"name": "Bad", "lat": 999, "lon": 0})
    assert bad_tgt.status_code == 400

    del_resp = client.delete("/api/targets/Austin")
    assert del_resp.status_code == 200
    assert len(del_resp.json()["targets"]) == 2

    patrol_resp = client.post("/api/patrol", json={"enabled": False, "run_now": True})
    assert patrol_resp.status_code == 200
    assert patrol_resp.json()["patrol"]["runs"] == 1
    assert patrol_resp.json()["history_count"] >= 2


def test_patrol_enable_with_run_now_does_not_double_scan_and_delete_errors(tmp_path: Path) -> None:
    """Enabling patrol with run_now=True runs once, and target delete returns 404/400."""
    agent = _make_mock_agent(tmp_path)
    app = create_app(agent=agent)
    with TestClient(app) as client:
        # Unknown target -> 404
        missing_del = client.delete("/api/targets/DoesNotExist")
        assert missing_del.status_code == 404

        # Delete down to 1 target, then deleting last -> 400
        assert client.delete("/api/targets/Test%20Highway").status_code == 200
        last_del = client.delete("/api/targets/Test%20Bunker")
        assert last_del.status_code == 400

        # Enabling patrol with run_now=True must execute exactly 1 tick, not 2
        on_resp = client.post("/api/patrol", json={"enabled": True, "run_now": True})
        assert on_resp.status_code == 200
        assert on_resp.json()["patrol"]["enabled"] is True
        assert on_resp.json()["patrol"]["runs"] == 1
        assert on_resp.json()["history_count"] == 1

        off_resp = client.post("/api/patrol", json={"enabled": False})
        assert off_resp.status_code == 200
        assert off_resp.json()["patrol"]["enabled"] is False


def test_scan_missing_connector_id_returns_400_and_dashboard_js_valid(tmp_path: Path) -> None:
    """Non-mock scan without llm_connection_id returns 400, and dashboard JS parses cleanly."""
    import re
    import shutil
    import subprocess

    bad_cfg = GatewayConfig(mock_mode=False, llm_connection_id="", github_connection_id="")
    agent = BarometricUncleAgent(config=bad_cfg, state_dir=tmp_path, mock_atmos=True)
    app = create_app(agent=agent)
    client = TestClient(app)

    scan_resp = client.post("/api/scan")
    assert scan_resp.status_code == 400
    assert "llm_connection_id" in scan_resp.json()["detail"]

    html = client.get("/").text
    script_match = re.search(r"<script>(.*)</script>", html, re.DOTALL)
    assert script_match is not None
    script_body = script_match.group(1)

    for fn_name in (
        "runScan",
        "fileAdvisory",
        "askUncle",
        "askPreset",
        "addPreset",
        "addCustomTarget",
        "removeTarget",
        "togglePatrol",
        "copyCheckpointCmd",
        "createCheckpoint",
        "copyFlyPost",
        "connectStream",
        "switchSynopticTarget",
        "toggleSideChat",
        "setupSideChatSync",
    ):
        assert f"function {fn_name}" in script_body

    node_bin = shutil.which("node")
    if node_bin:
        js_file = tmp_path / "dashboard.js"
        js_file.write_text(script_body, encoding="utf-8")
        proc = subprocess.run([node_bin, "--check", str(js_file)], capture_output=True, text=True, check=False)  # noqa: S603
        assert proc.returncode == 0, proc.stderr


def test_server_svg_cards_timeline_checkpoint_and_sse_stream(tmp_path: Path) -> None:
    """SVG cards, bunker timeline, checkpoints, SSE stream, and upgraded dashboard HTML work end-to-end."""
    agent = _make_mock_agent(tmp_path)
    app = create_app(agent=agent)
    client = TestClient(app)

    home = client.get("/")
    assert home.status_code == 200
    assert "Earth2Studio Synoptic Radar" in home.text
    assert "PROVENANCE: NOAA S3 GFS 0.25° BYTE-RANGE" in home.text
    assert 'id="synopticRadarImg"' in home.text
    assert "Live Zero-Secret Packet Inspector" in home.text
    assert 'id="cardPreview"' in home.text
    assert "Download SVG Card" in home.text
    assert "Copy @flydotio Post" in home.text
    assert "Bunker Timeline" in home.text
    assert "Snapshot Bunker Checkpoint" in home.text

    # /api/card/latest.svg auto-runs a scan when history is empty
    card_resp = client.get("/api/card/latest.svg")
    assert card_resp.status_code == 200
    assert "image/svg+xml" in card_resp.headers["content-type"]
    assert "<svg" in card_resp.text
    assert len(agent.history) == 1

    # /api/briefings/{index}/card.svg returns SVG for valid index and 404 for out-of-range
    idx_resp = client.get("/api/briefings/0/card.svg")
    assert idx_resp.status_code == 200
    assert "image/svg+xml" in idx_resp.headers["content-type"]
    assert "<svg" in idx_resp.text
    assert client.get("/api/briefings/99/card.svg").status_code == 404

    # /api/timeline and /api/checkpoint
    tl_before = client.get("/api/timeline")
    assert tl_before.status_code == 200
    assert "checkpoints" in tl_before.json()
    assert "diff" in tl_before.json()

    cp_resp = client.post("/api/checkpoint", json={"reason": "Pre-storm snapshot"})
    assert cp_resp.status_code == 200
    cp_data = cp_resp.json()
    assert cp_data["checkpoint"]
    assert len(cp_data["checkpoints"]) >= 1

    tl_after = client.get("/api/timeline")
    assert tl_after.status_code == 200
    assert len(tl_after.json()["checkpoints"]) >= 1

    # /api/stream yields initial status event
    stream_resp = client.get("/api/stream?once=true")
    assert stream_resp.status_code == 200
    assert "text/event-stream" in stream_resp.headers["content-type"]
    assert "event: status" in stream_resp.text
    assert "data: " in stream_resp.text


def test_server_synoptic_radar_endpoints(tmp_path: Path) -> None:
    """Earth2Studio Synoptic Radar SVG and JSON data endpoints return valid outputs."""
    agent = _make_mock_agent(tmp_path)
    app = create_app(agent=agent)
    client = TestClient(app)

    # Default (Denver) SVG
    resp_svg = client.get("/api/synoptic.svg")
    assert resp_svg.status_code == 200
    assert "image/svg+xml" in resp_svg.headers["content-type"]
    assert "no-cache" in resp_svg.headers.get("cache-control", "")
    assert "<svg" in resp_svg.text
    assert "EARTH2STUDIO SYNOPTIC TENSOR RADAR" in resp_svg.text

    # Target preset (Chicago) SVG
    resp_chicago = client.get("/api/synoptic.svg?target=chicago")
    assert resp_chicago.status_code == 200
    assert "image/svg+xml" in resp_chicago.headers["content-type"]
    assert "Chicago" in resp_chicago.text

    # Substring matching (Rockies -> Denver, Corridor -> Boston)
    resp_rockies = client.get("/api/synoptic.svg?target=rockies")
    assert resp_rockies.status_code == 200
    assert "Denver" in resp_rockies.text

    # Custom lat/lon
    resp_custom = client.get(
        "/api/synoptic.svg?lat=42.36&lon=-71.06&name=CustomBunker&elevation_m=50"
    )
    assert resp_custom.status_code == 200
    assert "CustomBunker" in resp_custom.text

    # JSON Data endpoint
    resp_data = client.get("/api/synoptic/data?target=denver")
    assert resp_data.status_code == 200
    data = resp_data.json()
    assert "center_name" in data
    assert "temp_grid" in data
    assert "msl_grid" in data
    assert "pressure_gradient_hpa_per_100km" in data
    assert "cavitation_boilover_index" in data
    assert "chinook_index" in data
    assert "boiling_point_c" in data


def test_synoptic_tool_and_negative_briefing_index(tmp_path: Path) -> None:
    agent = _make_mock_agent(tmp_path)
    app = create_app(agent=agent)
    client = TestClient(app)

    # 1. Ask question about Chinook and Rockies -> dispatches synoptic_analysis
    ask_resp = client.post("/api/ask", json={"question": "What is the Chinook wind and boiling point in the Denver Rockies?"})
    assert ask_resp.status_code == 200
    reply = ask_resp.json()["reply"]
    tool_names = [t.get("tool_name") for t in reply.get("tools_used", [])]
    assert "synoptic_analysis" in tool_names

    # 2. Negative briefing index
    client.post("/api/scan", json={})
    card_neg = client.get("/api/briefings/-1/card.svg")
    assert card_neg.status_code == 200
    assert "image/svg+xml" in card_neg.headers["content-type"]
    assert client.get("/api/briefings/-99/card.svg").status_code == 404

    # 3. Target with elevation
    add_resp = client.post("/api/targets", json={"name": "Leadville High Bunker", "lat": 39.25, "lon": -106.29, "elevation_m": 3094.0})
    assert add_resp.status_code == 200
    targets = add_resp.json()["targets"]
    leadville = next(t for t in targets if t["name"] == "Leadville High Bunker")
    assert leadville["elevation_m"] == 3094.0

    # 4. Status history items contain index
    status_resp = client.get("/api/status")
    assert status_resp.status_code == 200
    history = status_resp.json()["history"]
    assert len(history) >= 1
    assert "index" in history[-1]
