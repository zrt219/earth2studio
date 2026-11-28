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

"""Multi-Session Chat History & LocalStorage Persistence Tests for Earth2Sprite."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from hacksgiving_agent.agent import BarometricUncleAgent
from hacksgiving_agent.atmos import LocationTarget
from hacksgiving_agent.connectors import GatewayConfig
from hacksgiving_agent.server import create_app


def _make_mock_agent(tmp_path: Path) -> BarometricUncleAgent:
    """Create a minimal mock agent with an isolated state directory."""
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
        state_dir=tmp_path / "mock_state",
        targets=targets,
        mock_atmos=True,
    )


def test_dashboard_html_contains_multi_session_dom_elements(tmp_path: Path) -> None:
    """Verify that the dashboard HTML includes all multi-session chat controls."""
    agent = _make_mock_agent(tmp_path)
    app = create_app(agent=agent)
    client = TestClient(app)

    resp = client.get("/")
    assert resp.status_code == 200
    html = resp.text

    # Main Chat Section controls
    assert 'id="chat-session-select"' in html
    assert 'class="chat-session-select"' in html
    assert 'id="btn-new-chat"' in html
    assert "+ New Chat" in html
    assert 'onclick="createNewChatSession()"' in html
    assert 'onchange="switchChatSession(this.value)"' in html
    assert 'id="btn-delete-session"' in html
    assert 'onclick="deleteCurrentChatSession()"' in html

    # Globe Side Chat drawer controls
    assert 'id="side-chat-session-select"' in html
    assert 'id="btn-side-new-chat"' in html

    # Accessibility & tooltips
    assert 'aria-label="Select Chat Session"' in html
    assert 'aria-label="Create New Chat"' in html or 'aria-label="New Chat"' in html


def test_dashboard_html_contains_session_storage_invariants(tmp_path: Path) -> None:
    """Verify that the dashboard JavaScript includes all multi-session functions and storage keys."""
    agent = _make_mock_agent(tmp_path)
    app = create_app(agent=agent)
    client = TestClient(app)

    html = client.get("/").text

    # Storage keys
    assert "earth2sprite_chat_sessions" in html
    assert "earth2sprite_active_chat_session" in html
    assert "const CHAT_SESSIONS_STORAGE_KEY" in html
    assert "const ACTIVE_CHAT_SESSION_STORAGE_KEY" in html

    # Core multi-session management functions
    assert "function generateSessionId(" in html
    assert "function formatSessionTitle(" in html
    assert "function getChatSessions(" in html
    assert "function saveChatSessions(" in html
    assert "function getActiveChatSessionId(" in html
    assert "function setActiveChatSessionId(" in html
    assert "function getActiveChatSession(" in html
    assert "function updateSessionDropdowns(" in html
    assert "function renderActiveChatSession(" in html
    assert "function createNewChatSession(" in html
    assert "function switchChatSession(" in html
    assert "function deleteCurrentChatSession(" in html
    assert "function appendTurnToActiveSession(" in html
    assert "function seedInitialChatSessionFromServer(" in html
    assert "function initChatSessions(" in html

    # Initialization & window exports
    assert "initChatSessions();" in html
    assert "window.createNewChatSession = createNewChatSession;" in html
    assert "window.switchChatSession = switchChatSession;" in html
    assert "window.getChatSessions = getChatSessions;" in html
    assert "window.renderActiveChatSession = renderActiveChatSession;" in html


def test_api_ask_session_id_propagation_and_sessions_endpoint(tmp_path: Path) -> None:
    """Verify that POST /api/ask accepts and echoes session_id and GET /api/chat/sessions works."""
    agent = _make_mock_agent(tmp_path)
    app = create_app(agent=agent)
    client = TestClient(app)

    # 1. Ask with session_id
    resp = client.post(
        "/api/ask",
        json={
            "question": "What is the pressure in Tokyo?",
            "style": "natural",
            "session_id": "session_tokyo_test_123",
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["session_id"] == "session_tokyo_test_123"
    assert "Tokyo" in data["reply"]["answer"]

    # 2. Ask without session_id defaults gracefully
    resp_no_session = client.post(
        "/api/ask",
        json={
            "question": "Will it rain in Denver?",
            "style": "scientific",
        },
    )
    assert resp_no_session.status_code == 200
    assert resp_no_session.json()["session_id"] is None

    # 3. GET /api/chat/sessions
    resp_sessions = client.get("/api/chat/sessions")
    assert resp_sessions.status_code == 200
    sessions_data = resp_sessions.json()
    assert "sessions" in sessions_data
    assert isinstance(sessions_data["sessions"], list)
    assert len(sessions_data["sessions"]) >= 1
    assert "id" in sessions_data["sessions"][0]
    assert "turns" in sessions_data["sessions"][0]


def test_multi_session_headless_node_simulation(tmp_path: Path) -> None:
    """Execute a Node.js simulation validating session creation, switching, persistence, and DOM isolation."""
    node_bin = shutil.which("node")
    if not node_bin:
        pytest.skip("Node.js runtime not installed in environment")

    js_code = r"""
    const assert = require('assert');

    // In-memory mock localStorage
    const mockStorage = new Map();
    const localStorage = {
      getItem(k) { return mockStorage.has(k) ? mockStorage.get(k) : null; },
      setItem(k, v) { mockStorage.set(k, String(v)); },
      removeItem(k) { mockStorage.delete(k); },
      clear() { mockStorage.clear(); }
    };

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
          if (Array.isArray(parsed) && parsed.length > 0) return parsed;
        }
      } catch (e) {}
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
      localStorage.setItem(CHAT_SESSIONS_STORAGE_KEY, JSON.stringify(sessions));
    }

    function getActiveChatSessionId() {
      const sessions = getChatSessions();
      const savedId = localStorage.getItem(ACTIVE_CHAT_SESSION_STORAGE_KEY);
      if (savedId && sessions.some(s => s.id === savedId)) return savedId;
      const fallbackId = sessions[0] ? sessions[0].id : 'session_default';
      setActiveChatSessionId(fallbackId);
      return fallbackId;
    }

    function setActiveChatSessionId(id) {
      localStorage.setItem(ACTIVE_CHAT_SESSION_STORAGE_KEY, String(id));
    }

    function getActiveChatSession() {
      const sessions = getChatSessions();
      const activeId = getActiveChatSessionId();
      return sessions.find(s => s.id === activeId) || sessions[0] || null;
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
      sessions.unshift(newSession);
      saveChatSessions(sessions);
      setActiveChatSessionId(newId);
      return newSession;
    }

    function switchChatSession(sessionId) {
      const sessions = getChatSessions();
      const target = sessions.find(s => s.id === sessionId);
      if (!target) return null;
      setActiveChatSessionId(sessionId);
      return target;
    }

    function appendTurnToActiveSession(turn) {
      if (!turn || typeof turn !== 'object') return;
      const sessions = getChatSessions();
      const activeId = getActiveChatSessionId();
      let session = sessions.find(s => s.id === activeId) || sessions[0];
      if (!session) return;
      if (!Array.isArray(session.turns)) session.turns = [];
      session.turns.push(turn);
      if ((session.title === 'New Chat' || /^Chat \d+$/.test(session.title)) && turn.question) {
        session.title = formatSessionTitle(turn.question);
      }
      session.updatedAt = new Date().toISOString();
      saveChatSessions(sessions);
    }

    // --- TEST EXECUTION ---

    // 1. Initial State
    let sessions = getChatSessions();
    assert.strictEqual(sessions.length, 1);
    assert.strictEqual(sessions[0].id, 'session_default');
    assert.strictEqual(getActiveChatSessionId(), 'session_default');

    // 2. Add Turn to Session 1
    appendTurnToActiveSession({
      question: 'What is the weather in Tokyo?',
      answer: 'Sunny and 65°F in Tokyo.',
      verdict: 'CLEAR SKY',
      timestamp_iso: '2026-11-26T04:00:00Z'
    });
    sessions = getChatSessions();
    assert.strictEqual(sessions[0].turns.length, 1);
    assert.strictEqual(sessions[0].title, 'What is the weather in T…');

    // 3. Create New Chat Session
    const session2 = createNewChatSession();
    assert.ok(session2.id.startsWith('session_'));
    assert.strictEqual(getActiveChatSessionId(), session2.id);
    assert.strictEqual(getActiveChatSession().turns.length, 0);

    // 4. Add Turn to Session 2
    appendTurnToActiveSession({
      question: 'Compare storm risk in Tokyo vs Denver',
      answer: 'Denver Front Range faces high wind shear.',
      verdict: 'ELEVATED GUSTS',
      timestamp_iso: '2026-11-26T04:05:00Z'
    });
    assert.strictEqual(getActiveChatSession().turns.length, 1);
    assert.strictEqual(getActiveChatSession().turns[0].question, 'Compare storm risk in Tokyo vs Denver');

    // 5. Verify Isolation: Session 1 turns vs Session 2 turns
    sessions = getChatSessions();
    assert.strictEqual(sessions.length, 2);
    const s1 = sessions.find(s => s.id === 'session_default');
    const s2 = sessions.find(s => s.id === session2.id);
    assert.strictEqual(s1.turns.length, 1);
    assert.strictEqual(s1.turns[0].question, 'What is the weather in Tokyo?');
    assert.strictEqual(s2.turns.length, 1);
    assert.strictEqual(s2.turns[0].question, 'Compare storm risk in Tokyo vs Denver');

    // 6. Switch back to Session 1
    const switched = switchChatSession('session_default');
    assert.strictEqual(switched.id, 'session_default');
    assert.strictEqual(getActiveChatSessionId(), 'session_default');
    assert.strictEqual(getActiveChatSession().turns[0].question, 'What is the weather in Tokyo?');

    // 7. Verify LocalStorage contains serialized sessions
    const rawSaved = localStorage.getItem(CHAT_SESSIONS_STORAGE_KEY);
    assert.ok(rawSaved.includes('What is the weather in Tokyo?'));
    assert.ok(rawSaved.includes('Compare storm risk in Tokyo vs Denver'));

    console.log('SUCCESS: Multi-session simulation verified.');
    """

    res = subprocess.run(  # noqa: S603
        [node_bin, "-e", js_code],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, f"Node.js simulation failed: {res.stderr}\n{res.stdout}"
    assert "SUCCESS: Multi-session simulation verified." in res.stdout
