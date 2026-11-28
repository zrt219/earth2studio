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

"""Unit and integration tests for chat styles (natural vs scientific),

/api/ask endpoint validation, and regression tests against chat blinking/re-rendering.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from hacksgiving_agent.agent import BarometricUncleAgent
from hacksgiving_agent.atmos import LocationTarget
from hacksgiving_agent.connectors import GatewayConfig, LLMConnectorClient
from hacksgiving_agent.server import create_app


def _make_mock_agent(tmp_path: Path) -> BarometricUncleAgent:
    config = GatewayConfig(
        llm_connection_id="openrouter-test",
        github_connection_id="github-test",
        github_repo="owner/barometric-bunker",
        mock_mode=True,
    )
    targets = [
        LocationTarget(name="Tokyo", lat=35.68, lon=139.76, purpose="hub"),
        LocationTarget(name="Denver", lat=39.74, lon=-104.99, purpose="elevation"),
    ]
    return BarometricUncleAgent(
        config=config,
        targets=targets,
        state_dir=tmp_path,
        mock_atmos=True,
    )


# ============================================================================
# 1. UNIT TESTS: Weather Phrasing & Chat Style Helpers (connectors.py)
# ============================================================================


def test_unit_weather_phrasing_helpers() -> None:
    """Test temperature, wind, and intuitive feel phrasing helpers in connectors.py."""
    # Temperature formatting (°C and °F)
    assert LLMConnectorClient._format_temp_both(None) == "mild temperatures"
    assert LLMConnectorClient._format_temp_both(0.0) == "0.0°C (32°F)"
    assert LLMConnectorClient._format_temp_both(20.0) == "20.0°C (68°F)"
    assert LLMConnectorClient._format_temp_both(-10.0) == "-10.0°C (14°F)"

    # Wind formatting in plain English
    assert LLMConnectorClient._format_wind_natural(None) == "calm conditions"
    assert "gentle breeze" in LLMConnectorClient._format_wind_natural(2.0)
    assert "moderate breeze" in LLMConnectorClient._format_wind_natural(7.0)
    assert "breezy winds" in LLMConnectorClient._format_wind_natural(12.0)
    assert "strong gusty winds" in LLMConnectorClient._format_wind_natural(22.0)

    # Intuitive weather feel descriptions
    assert LLMConnectorClient._natural_weather_feel(None, None) == "comfortable"
    assert LLMConnectorClient._natural_weather_feel(-8.0, 4.0) == "freezing cold"
    assert LLMConnectorClient._natural_weather_feel(1.0, 10.0) == "bitterly chilly"
    assert LLMConnectorClient._natural_weather_feel(1.0, 2.0) == "very cold"
    assert LLMConnectorClient._natural_weather_feel(8.0, 11.0) == "brisk and windy"
    assert LLMConnectorClient._natural_weather_feel(8.0, 4.0) == "crisp and cool"
    assert LLMConnectorClient._natural_weather_feel(16.0, 10.0) == "breezy and cool"
    assert LLMConnectorClient._natural_weather_feel(16.0, 3.0) == "mild and pleasant"
    assert LLMConnectorClient._natural_weather_feel(22.0, 2.0) == "warm and comfortable"
    assert LLMConnectorClient._natural_weather_feel(28.0, 2.0) == "warm"
    assert LLMConnectorClient._natural_weather_feel(35.0, 2.0) == "hot"


def test_chat_styles_single_city_contrast() -> None:
    """Compare natural vs scientific responses for a single city query."""
    cfg = GatewayConfig(llm_provider="openrouter", llm_connection_id="", mock_mode=False)
    client = LLMConnectorClient(cfg)

    prompt = (
        "Location Telemetry:\n"
        "- Seattle [query_target]: temp=12.5C, wind=5.5m/s, msl=1016.0hPa, 6h_delta=-1.2hPa, elev=50.0m, boil=99.8C, risk=15.0/100 (LOW)\n"
        "Synoptic Kinematics:\n"
        "- Seattle: grad=1.45, adv=-0.25, div=0.12, vorticity=3.10, rossby=45.0\n"
        "QUESTION: What is the weather like in Seattle?"
    )

    # 1. Natural Style (Everyday ChatGPT experience)
    raw_nat = client.synthesize_local_response("CONVERSATIONAL", prompt, style="natural")
    nat_data = json.loads(raw_nat)
    assert "Seattle" in nat_data["answer"]
    assert "12.5°C" in nat_data["answer"]
    assert "54°F" in nat_data["answer"]
    # Natural style omits dense equation keywords
    assert "antoine" not in nat_data["answer"].lower()
    assert "hypsometric" not in nat_data["answer"].lower()
    assert "vorticity" not in nat_data["answer"].lower()
    assert "//" not in nat_data["verdict"]

    # 2. Scientific Style (Meteorologist & Researcher depth)
    raw_sci = client.synthesize_local_response("SCIENTIFIC", prompt, style="scientific")
    sci_data = json.loads(raw_sci)
    assert "Seattle" in sci_data["answer"]
    assert "MSL 1016.0 hPa" in sci_data["answer"]
    assert "Pressure gradient" in sci_data["answer"] or "hPa/100km" in sci_data["answer"]
    assert "OBSERVATION ACTIVE // SEATTLE" in sci_data["verdict"]


def test_chat_styles_comparative_contrast() -> None:
    """Compare natural vs scientific responses for a multi-city comparison."""
    cfg = GatewayConfig(llm_provider="openrouter", llm_connection_id="", mock_mode=False)
    client = LLMConnectorClient(cfg)

    prompt = (
        "Location Telemetry:\n"
        "- Miami [query_target]: temp=28.0C, wind=6.0m/s, msl=1012.0hPa, 6h_delta=-0.5hPa, elev=2.0m, boil=100.0C, risk=20.0/100 (LOW)\n"
        "- Minneapolis [query_target]: temp=-2.0C, wind=12.0m/s, msl=1005.0hPa, 6h_delta=-4.0hPa, elev=260.0m, boil=99.1C, risk=70.0/100 (SEVERE)\n"
        "QUESTION: Compare conditions in Miami vs Minneapolis"
    )

    # Natural style
    nat_data = json.loads(client.synthesize_local_response("CONVERSATIONAL", prompt, style="natural"))
    assert "Miami" in nat_data["answer"]
    assert "Minneapolis" in nat_data["answer"]
    assert "28.0°C (82°F)" in nat_data["answer"]
    assert "-2.0°C (28°F)" in nat_data["answer"]
    assert "calmer & milder" in nat_data["verdict"].lower() or "miami" in nat_data["verdict"].lower()
    assert "//" not in nat_data["verdict"]

    # Scientific style
    sci_data = json.loads(client.synthesize_local_response("SCIENTIFIC", prompt, style="scientific"))
    assert "Miami" in sci_data["answer"]
    assert "Minneapolis" in sci_data["answer"]
    assert "COMPARATIVE ANALYSIS" in sci_data["verdict"]


def test_chat_styles_elevation_thermodynamics_contrast() -> None:
    """Compare natural vs scientific advice for high-altitude frying/boiling queries."""
    cfg = GatewayConfig(llm_provider="openrouter", llm_connection_id="", mock_mode=False)
    client = LLMConnectorClient(cfg)

    prompt = (
        "Location Telemetry:\n"
        "- Denver [query_target]: temp=4.0C, wind=10.0m/s, msl=1018.0hPa, 6h_delta=+1.0hPa, elev=1609.0m, sfc_p=835.0hPa, boil=94.6C, risk=35.0/100 (MODERATE)\n"
        "Synoptic Kinematics:\n"
        "- Denver: elev=1609m, cavitation=24.0, boil=94.6\n"
        "QUESTION: Can I deep-fry a turkey at high elevation in Denver?"
    )

    # Natural style gives intuitive safety advice
    nat_data = json.loads(client.synthesize_local_response("CONVERSATIONAL", prompt, style="natural"))
    assert "Denver" in nat_data["answer"]
    assert "94.6°C" in nat_data["answer"]
    assert "turkey" in nat_data["answer"].lower() or "fry" in nat_data["answer"].lower()
    assert "//" not in nat_data["verdict"]

    # Scientific style references Antoine and hypsometric physics
    sci_data = json.loads(client.synthesize_local_response("SCIENTIFIC", prompt, style="scientific"))
    assert "Antoine" in sci_data["answer"] or "Hypsometric" in sci_data["answer"]
    assert "THERMODYNAMIC SOUNDING" in sci_data["verdict"]


# ============================================================================
# 2. INTEGRATION TESTS: /api/ask Endpoint Validation & Execution
# ============================================================================


def test_api_ask_malformed_json_returns_400(tmp_path: Path) -> None:
    """POST /api/ask with invalid non-JSON body must return HTTP 400."""
    agent = _make_mock_agent(tmp_path)
    app = create_app(agent=agent)
    client = TestClient(app)

    resp = client.post(
        "/api/ask",
        content="this is not valid json",
        headers={"Content-Type": "application/json"},
    )
    assert resp.status_code == 400
    assert "Invalid JSON body" in resp.json()["detail"]


def test_api_ask_non_dict_json_returns_400(tmp_path: Path) -> None:
    """POST /api/ask with a JSON list or primitive must return HTTP 400."""
    agent = _make_mock_agent(tmp_path)
    app = create_app(agent=agent)
    client = TestClient(app)

    resp_list = client.post("/api/ask", json=["question", "in", "array"])
    assert resp_list.status_code == 400
    assert "question is required" in resp_list.json()["detail"]

    resp_str = client.post("/api/ask", json="just a raw string")
    assert resp_str.status_code == 400
    assert "question is required" in resp_str.json()["detail"]


def test_api_ask_missing_and_empty_question_returns_400(tmp_path: Path) -> None:
    """POST /api/ask with missing, empty, or whitespace-only question returns HTTP 400."""
    agent = _make_mock_agent(tmp_path)
    app = create_app(agent=agent)
    client = TestClient(app)

    # Missing question key
    resp_empty_obj = client.post("/api/ask", json={})
    assert resp_empty_obj.status_code == 400
    assert "question is required" in resp_empty_obj.json()["detail"]

    # Empty string question
    resp_empty_str = client.post("/api/ask", json={"question": ""})
    assert resp_empty_str.status_code == 400
    assert "question is required" in resp_empty_str.json()["detail"]

    # Whitespace-only questions
    resp_ws = client.post("/api/ask", json={"question": "   \t \n   "})
    assert resp_ws.status_code == 400
    assert "question is required" in resp_ws.json()["detail"]


def test_api_ask_natural_style_success(tmp_path: Path) -> None:
    """POST /api/ask with style='natural' returns 200 with formatted friendly response."""
    agent = _make_mock_agent(tmp_path)
    app = create_app(agent=agent)
    client = TestClient(app)

    resp = client.post(
        "/api/ask",
        json={"question": "How is the weather in Tokyo right now?", "style": "natural"},
    )
    assert resp.status_code == 200
    data = resp.json()

    # Core response envelope
    assert "reply" in data
    assert "chat_history" in data
    assert "audit_log" in data
    assert "zero_secrets_proof" in data

    # Reply structure
    reply = data["reply"]
    assert reply["question"] == "How is the weather in Tokyo right now?"
    assert reply["style"] == "natural"
    assert "Tokyo" in reply["answer"]
    assert "°F" in reply["answer"]
    assert "//" not in reply["verdict"]
    assert isinstance(reply["tools_used"], list)
    assert "checkpoint_recommended" in reply

    # Zero-secret verification
    assert data["zero_secrets_proof"]["zero_secrets"] is True
    assert all(entry["auth_headers_sent"] is False for entry in data["audit_log"])

    # Chat history length
    assert len(data["chat_history"]) == 1
    assert data["chat_history"][0]["question"] == reply["question"]


def test_api_ask_scientific_style_success(tmp_path: Path) -> None:
    """POST /api/ask with style='scientific' returns 200 with scientific telemetry."""
    agent = _make_mock_agent(tmp_path)
    app = create_app(agent=agent)
    client = TestClient(app)

    resp = client.post(
        "/api/ask",
        json={"question": "What is the pressure gradient in Tokyo?", "style": "scientific"},
    )
    assert resp.status_code == 200
    data = resp.json()

    reply = data["reply"]
    assert reply["style"] == "scientific"
    assert "Tokyo" in reply["answer"]
    assert "OBSERVATION ACTIVE" in reply["verdict"] or "hPa" in reply["answer"]
    assert len(data["chat_history"]) == 1


def test_api_ask_style_default_and_graceful_fallback(tmp_path: Path) -> None:
    """POST /api/ask defaults to 'natural' when omitted or invalid, without crashing."""
    agent = _make_mock_agent(tmp_path)
    app = create_app(agent=agent)
    client = TestClient(app)

    # 1. Style omitted -> defaults to natural
    resp_default = client.post(
        "/api/ask",
        json={"question": "Will it rain today in Tokyo?"},
    )
    assert resp_default.status_code == 200
    assert resp_default.json()["reply"]["style"] == "natural"

    # 2. Unknown style -> falls back to natural safely
    resp_fallback = client.post(
        "/api/ask",
        json={"question": "What is the wind in Denver?", "style": "unknown_matrix_mode"},
    )
    assert resp_fallback.status_code == 200
    assert resp_fallback.json()["reply"]["style"] == "natural"
    assert "Denver" in resp_fallback.json()["reply"]["answer"]


def test_api_ask_multi_turn_history_persistence(tmp_path: Path) -> None:
    """POST /api/ask accumulates successive turns across conversation rounds."""
    agent = _make_mock_agent(tmp_path)
    app = create_app(agent=agent)
    client = TestClient(app)

    resp1 = client.post("/api/ask", json={"question": "Question 1: Tokyo", "style": "natural"})
    assert resp1.status_code == 200
    assert len(resp1.json()["chat_history"]) == 1

    resp2 = client.post("/api/ask", json={"question": "Question 2: Denver", "style": "scientific"})
    assert resp2.status_code == 200
    hist = resp2.json()["chat_history"]
    assert len(hist) == 2
    assert hist[0]["question"] == "Question 1: Tokyo"
    assert hist[1]["question"] == "Question 2: Denver"
    assert hist[0]["style"] == "natural"
    assert hist[1]["style"] == "scientific"


# ============================================================================
# 3. REGRESSION TESTS: Chat Feed Blinking Prevention & DOM Diffing
# ============================================================================


def test_anti_blinking_server_source_invariants(tmp_path: Path) -> None:
    """Verify that server.py contains all DOM diffing and anti-blinking constructs."""
    agent = _make_mock_agent(tmp_path)
    app = create_app(agent=agent)
    client = TestClient(app)

    html = client.get("/").text

    # 1. Core DOM diffing & signature functions must be present
    assert "function getTurnSignature(" in html
    assert "function diffAndPatchChatFeed(" in html
    assert "function getAllChatFeeds(" in html
    assert "function buildTurnElement(" in html

    # 2. Key anti-blinking signatures and guards
    # (a) Turn signature must include question, timestamp, verdict, tools, and answer
    assert "getTurnSignature(turn)" in html
    assert "data-turn-sig" in html

    # (b) Exact match early return: when turns match 1:1, do zero mutations
    assert "existingSigs.every((sig, idx) => sig === newSigs[idx])" in html

    # (c) Pure append optimization: when new turns are appended, only append new nodes
    assert "isPureAppend" in html
    assert "feedEl.appendChild(newEl)" in html

    # (d) Preserving open state of <details class="chat-tools-toggle">
    assert "openDetailsByQuestion" in html
    assert "details.chat-tools-toggle" in html

    # (e) No unconditional innerHTML reset on chatHistory in refreshStatus
    # (refreshStatus must invoke getAllChatFeeds and diffAndPatchChatFeed instead)
    assert "diffAndPatchChatFeed(feed, uniqueTurns)" in html


def test_anti_blinking_node_execution_simulation(tmp_path: Path) -> None:
    """Execute a Node.js simulation validating that DOM diffing preserves elements and details open state."""
    node_bin = shutil.which("node")
    if not node_bin:
        pytest.skip("Node.js runtime not installed in environment")
    assert node_bin is not None

    # This test script implements the exact logic from server.py inside a headless JS runner
    # with mock DOM elements to verify zero mutations on identical ticks and details retention.
    js_simulation_script = r"""
    const assert = require('assert');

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

    // Mock DOM node for testing
    class MockElement {
      constructor(tagName, className = '') {
        this.tagName = tagName;
        this.className = className;
        this.attributes = {};
        this.children = [];
        this.open = false; // for <details>
      }
      setAttribute(k, v) { this.attributes[k] = String(v); }
      getAttribute(k) { return this.attributes[k] || null; }
      appendChild(child) {
        const idx = this.children.indexOf(child);
        if (idx !== -1) this.children.splice(idx, 1);
        this.children.push(child);
        return child;
      }
      remove() {
        if (this.parent) {
          const idx = this.parent.children.indexOf(this);
          if (idx !== -1) this.parent.children.splice(idx, 1);
        }
      }
      querySelectorAll(selector) {
        const results = [];
        const check = (node) => {
          if (selector === '.chat-turn-pair' && node.className.includes('chat-turn-pair')) results.push(node);
          if (selector === '.chat-turn-pair:not(.chat-typing-indicator)' && node.className.includes('chat-turn-pair') && !node.className.includes('chat-typing-indicator')) results.push(node);
          for (const c of node.children) check(c);
        };
        for (const c of this.children) check(c);
        return results;
      }
      querySelector(selector) {
        if (selector === '.chat-empty') return this.children.find(c => c.className.includes('chat-empty')) || null;
        if (selector === 'details.chat-tools-toggle') {
          for (const c of this.children) {
            if (c.className.includes('chat-tools-toggle')) return c;
            const sub = c.querySelector(selector);
            if (sub) return sub;
          }
        }
        return null;
      }
    }

    function buildMockTurnElement(turn, sig) {
      const el = new MockElement('div', 'chat-turn-pair');
      el.setAttribute('data-turn-sig', sig);
      el.setAttribute('data-turn-q', turn.question || '');
      const details = new MockElement('details', 'chat-tools-toggle');
      el.appendChild(details);
      return el;
    }

    function diffAndPatchChatFeed(feedEl, uniqueTurns, buildFn) {
      if (!feedEl) return;
      if (!uniqueTurns || uniqueTurns.length === 0) return;

      const newSigs = uniqueTurns.map(getTurnSignature);
      const existingTurnEls = feedEl.querySelectorAll('.chat-turn-pair:not(.chat-typing-indicator)');
      const existingSigs = existingTurnEls.map(el => el.getAttribute('data-turn-sig') || '');

      // 1. Exact match check (No blinking, zero DOM operations)
      if (existingSigs.length === newSigs.length && existingSigs.every((sig, idx) => sig === newSigs[idx])) {
        return 'EXACT_MATCH_NOOP';
      }

      // 2. Pure append check
      const isPureAppend = (
        existingSigs.length > 0 &&
        newSigs.length > existingSigs.length &&
        existingSigs.every((sig, idx) => sig === newSigs[idx])
      );

      if (isPureAppend) {
        for (let i = existingSigs.length; i < newSigs.length; i++) {
          const newEl = buildFn(uniqueTurns[i], newSigs[i]);
          feedEl.appendChild(newEl);
        }
        return 'PURE_APPEND';
      }

      // 3. General reconciliation
      const existingBySig = new Map();
      const openDetailsByQuestion = new Map();
      existingTurnEls.forEach(el => {
        const sig = el.getAttribute('data-turn-sig');
        if (sig && !existingBySig.has(sig)) existingBySig.set(sig, el);
        const q = el.getAttribute('data-turn-q');
        const details = el.querySelector('details.chat-tools-toggle');
        if (q && details && details.open) openDetailsByQuestion.set(q, true);
      });

      const targetNodes = [];
      newSigs.forEach((sig, idx) => {
        let node = existingBySig.get(sig);
        if (!node) {
          node = buildFn(uniqueTurns[idx], sig);
          const q = uniqueTurns[idx].question;
          if (q && openDetailsByQuestion.get(q)) {
            const d = node.querySelector('details.chat-tools-toggle');
            if (d) d.open = true;
          }
        }
        targetNodes.push(node);
      });

      existingTurnEls.forEach(el => {
        if (!targetNodes.includes(el)) el.remove();
      });
      targetNodes.forEach(node => feedEl.appendChild(node));
      return 'RECONCILED';
    }

    // --- EXECUTE VERIFICATION STEPS ---
    const feed = new MockElement('div', 'chat-feed');

    const turns1 = [
      { question: 'Q1', timestamp_iso: '2026-11-25T18:00:00Z', verdict: 'V1', answer: 'A1', tools_used: [{tool_name: 't1'}] },
      { question: 'Q2', timestamp_iso: '2026-11-25T18:01:00Z', verdict: 'V2', answer: 'A2', tools_used: [] }
    ];

    // Initial render
    diffAndPatchChatFeed(feed, turns1, buildMockTurnElement);
    assert.strictEqual(feed.children.length, 2, 'Initial mount must have 2 turns');
    const firstNodeRef = feed.children[0];
    const secondNodeRef = feed.children[1];

    // User opens details toggle on turn 1
    const d1 = firstNodeRef.querySelector('details.chat-tools-toggle');
    assert(d1, 'Turn 1 must have details element');
    d1.open = true;

    // STEP A: Simulated status refresh tick every 4s with IDENTICAL turns
    const actionA = diffAndPatchChatFeed(feed, turns1, buildMockTurnElement);
    assert.strictEqual(actionA, 'EXACT_MATCH_NOOP', 'Status heartbeat with identical turns must be a NOOP');
    assert.strictEqual(feed.children[0], firstNodeRef, 'Node 1 reference must be completely untouched');
    assert.strictEqual(feed.children[1], secondNodeRef, 'Node 2 reference must be completely untouched');
    assert.strictEqual(d1.open, true, 'User open details state MUST be preserved without collapsing');

    // STEP B: Simulated append of new turn 3
    const turns2 = [
      ...turns1,
      { question: 'Q3', timestamp_iso: '2026-11-25T18:02:00Z', verdict: 'V3', answer: 'A3', tools_used: [] }
    ];
    const actionB = diffAndPatchChatFeed(feed, turns2, buildMockTurnElement);
    assert.strictEqual(actionB, 'PURE_APPEND', 'Appending new turn must take the pure append branch');
    assert.strictEqual(feed.children.length, 3, 'Feed must now have 3 turns');
    assert.strictEqual(feed.children[0], firstNodeRef, 'Existing Node 1 was NOT destroyed or recreated');
    assert.strictEqual(feed.children[1], secondNodeRef, 'Existing Node 2 was NOT destroyed or recreated');
    assert.strictEqual(d1.open, true, 'User open details state on Node 1 is STILL preserved');

    console.log('ALL_DOM_DIFF_TESTS_PASSED');
    """

    res = subprocess.run(  # noqa: S603
        [node_bin, "-e", js_simulation_script],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, f"Node simulation failed:\nStdout: {res.stdout}\nStderr: {res.stderr}"
    assert "ALL_DOM_DIFF_TESTS_PASSED" in res.stdout


def test_dashboard_js_node_syntax_check(tmp_path: Path) -> None:
    """Extract embedded client-side script from server.py and verify zero syntax errors using node --check."""
    node_bin = shutil.which("node")
    if not node_bin:
        pytest.skip("Node.js runtime not installed in environment")
    assert node_bin is not None

    agent = _make_mock_agent(tmp_path)
    app = create_app(agent=agent)
    client = TestClient(app)

    html = client.get("/").text
    script_match = re.search(r"<script>(.*)</script>", html, re.DOTALL)
    assert script_match is not None, "Dashboard HTML must contain an embedded <script> block"
    script_body = script_match.group(1)

    tmp_script = tmp_path / "dashboard_client.js"
    tmp_script.write_text(script_body, encoding="utf-8")

    res = subprocess.run(  # noqa: S603
        [node_bin, "--check", str(tmp_script)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, f"Client JavaScript has syntax errors:\n{res.stderr}"


def test_chat_side_panel_live_synchronization(tmp_path: Path) -> None:
    """Verify live synchronization contract between main dashboard chat and fullscreen side chat."""
    agent = _make_mock_agent(tmp_path)
    app = create_app(agent=agent)
    client = TestClient(app)

    html = client.get("/").text

    # 1. Chat Feeds
    assert 'id="chat-feed"' in html
    assert 'id="side-chat-feed"' in html

    # 2. Chat Inputs & Buttons
    assert 'id="chat-input"' in html
    assert 'id="side-chat-input"' in html
    assert 'id="btn-ask"' in html
    assert 'id="btn-side-ask"' in html

    # 3. Style Toggles (both main and fullscreen side drawer)
    assert 'id="chat-style-toggle"' in html
    assert 'id="side-chat-style-toggle"' in html
    assert 'role="group"' in html
    assert 'aria-label="Response Style"' in html

    # Style options present on both toggles
    assert 'data-style="natural"' in html
    assert 'data-style="scientific"' in html

    # 4. Suggestion Chips (both main and side drawer)
    assert 'id="main-chat-chips"' in html
    assert 'id="side-chat-chips"' in html
    preset_queries = [
        "What is the weather in Tokyo?",
        "Compare storm risk in Tokyo vs Denver",
        "Pinpoint strongest jetstream",
    ]
    for q in preset_queries:
        assert f'data-preset-query="{q}"' in html

    # 5. Synchronization functions present in client script
    assert "setupSideChatSync" in html
    assert "syncActiveSuggestionChip" in html
    assert "toggleSideChat" in html
    assert "getAllChatFeeds" in html
    assert "showChatTypingIndicator" in html
    assert "hideChatTypingIndicator" in html


def test_chat_ui_refinements_html_and_css(tmp_path: Path) -> None:
    """Test premium chat UI refinements: copy buttons, relative timestamps, smooth scrolling, and style indicators."""
    agent = _make_mock_agent(tmp_path)
    app = create_app(agent=agent)
    client = TestClient(app)

    html = client.get("/").text

    # 1. Copy-to-Clipboard Refinements
    assert ".chat-copy-btn" in html
    assert "copyAssistantAnswer" in html
    assert "copy-status-text" in html
    assert "copy-icon" in html
    assert "check-icon" in html
    assert 'aria-label="Copy response to clipboard"' in html or 'data-tooltip="Copy response"' in html
    assert "navigator.clipboard" in html
    assert "execCommand('copy')" in html  # Resilient fallback

    # 2. Subtle Relative Timestamps
    assert "function formatRelativeTime(" in html
    assert "function formatFullTimestamp(" in html
    assert "function updateChatTimestamps(" in html
    assert ".chat-timestamp" in html
    assert "data-timestamp-iso" in html
    assert "just now" in html
    assert "m ago" in html

    # 3. Smooth Auto-Scroll and Containment
    assert "function scrollChatFeedToBottom(" in html
    assert "function scrollAllChatFeeds(" in html
    assert "scroll-behavior: smooth" in html
    assert "overscroll-behavior-y: contain" in html
    assert "requestAnimationFrame" in html

    # 4. Clear Style Toggle Indicator
    assert ".style-indicator-dot" in html
    assert 'class="chat-style-btn active"' in html
    assert 'data-style="natural"' in html
    assert 'data-style="scientific"' in html
    assert "chat-style-changed" in html
    assert "CHAT_STYLE_STORAGE_KEY" in html

    # 5. Zero-Blinking DOM Stability
    assert "function diffAndPatchChatFeed(" in html
    assert "function getTurnSignature(" in html
    assert "existingSigs.every((sig, idx) => sig === newSigs[idx])" in html
    assert "isPureAppend" in html


def test_chat_ui_node_simulation_refinements(tmp_path: Path) -> None:
    """Headless Node.js simulation validating relative time formatting, copy attributes, and non-mutating timestamp updates."""
    node_bin = shutil.which("node")
    if not node_bin:
        pytest.skip("Node.js runtime not installed in environment")

    js_code = r"""
    const assert = require('assert');

    function formatRelativeTime(isoString, nowMs) {
      if (!isoString) return '';
      try {
        const date = new Date(isoString);
        if (isNaN(date.getTime())) return '';
        const now = nowMs || Date.now();
        const diffMs = now - date.getTime();
        const diffSec = Math.floor(diffMs / 1000);
        if (diffSec < 45) return 'just now';
        if (diffSec < 90) return '1m ago';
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

    // 1. Validate relative timestamp math across intervals
    const now = 1732560000000;
    assert.strictEqual(formatRelativeTime(new Date(now - 15000).toISOString(), now), 'just now');
    assert.strictEqual(formatRelativeTime(new Date(now - 75000).toISOString(), now), '1m ago');
    assert.strictEqual(formatRelativeTime(new Date(now - 300000).toISOString(), now), '5m ago');
    assert.strictEqual(formatRelativeTime(new Date(now - 7200000).toISOString(), now), '2h ago');
    assert.strictEqual(formatRelativeTime(new Date(now - 86400000 * 2).toISOString(), now), '2d ago');

    // 2. Validate mock DOM diffing with in-place timestamp updates (zero blinking)
    class MockElement {
      constructor(tag, cls = '') {
        this.tag = tag;
        this.className = cls;
        this.attrs = {};
        this.children = [];
        this.textContent = '';
      }
      setAttribute(k, v) { this.attrs[k] = String(v); }
      getAttribute(k) { return this.attrs[k] || null; }
      appendChild(c) { this.children.push(c); return c; }
      querySelectorAll(selector) {
        const res = [];
        const match = (el) => {
          if (selector === '.chat-timestamp[data-timestamp-iso]' && el.className.includes('chat-timestamp') && el.attrs['data-timestamp-iso']) {
            res.push(el);
          }
          if (selector === '.chat-copy-btn' && el.className.includes('chat-copy-btn')) {
            res.push(el);
          }
          el.children.forEach(match);
        };
        this.children.forEach(match);
        return res;
      }
    }

    const feed = new MockElement('div', 'chat-feed');
    const turnPair = new MockElement('div', 'chat-turn-pair');
    turnPair.setAttribute('data-turn-sig', '1__Q__2026-11-25T18:00:00Z__V__0__A');

    const asstMsg = new MockElement('div', 'chat-msg-assistant');
    const tsSpan = new MockElement('span', 'chat-timestamp');
    tsSpan.setAttribute('data-timestamp-iso', new Date(now - 15000).toISOString());
    tsSpan.textContent = 'just now';

    const copyBtn = new MockElement('button', 'chat-copy-btn');
    copyBtn.setAttribute('data-copy-text', 'Clear skies and brisk wind');

    asstMsg.appendChild(tsSpan);
    asstMsg.appendChild(copyBtn);
    turnPair.appendChild(asstMsg);
    feed.appendChild(turnPair);

    const initialTurnNode = feed.children[0];
    const initialTsNode = tsSpan;

    // Simulate updateChatTimestamps after 2 minutes elapse
    function updateChatTimestamps(scope, customNow) {
      const els = scope.querySelectorAll('.chat-timestamp[data-timestamp-iso]');
      els.forEach(el => {
        const iso = el.getAttribute('data-timestamp-iso');
        if (iso) {
          const rel = formatRelativeTime(iso, customNow);
          if (rel && el.textContent !== rel) el.textContent = rel;
        }
      });
    }

    updateChatTimestamps(feed, now + 120000);

    // Verify leaf text changed to '2m ago'
    assert.strictEqual(tsSpan.textContent, '2m ago');
    // Verify structural DOM nodes are identical references (zero recreation, zero blinking)
    assert.strictEqual(feed.children[0], initialTurnNode);
    assert.strictEqual(asstMsg.children[0], initialTsNode);
    assert.strictEqual(copyBtn.getAttribute('data-copy-text'), 'Clear skies and brisk wind');

    console.log('Chat UI simulation passed successfully.');
    """

    sim_file = tmp_path / "chat_ui_sim.js"
    sim_file.write_text(js_code, encoding="utf-8")
    proc = subprocess.run([node_bin, str(sim_file)], capture_output=True, text=True, check=False)  # noqa: S603
    assert proc.returncode == 0, proc.stderr
    assert "Chat UI simulation passed successfully." in proc.stdout


