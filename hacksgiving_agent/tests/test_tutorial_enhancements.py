# SPDX-FileCopyrightText: Copyright (c) 2024-2026 NVIDIA CORPORATION & AFFILIATES.
# SPDX-FileCopyrightText: All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Unit and integration tests for Earth2Sprite 5-step interactive guided tutorial.

Verifies interactive spotlighting and step structure for:
- Step 1: 12ms Server (.hud-grid, /api/architecture, 12 ms always-warm runtime)
- Step 2: 3D Globe & Fullscreen Side Chat (#globe-hero-card, #globe-side-chat, toggleSideChat)
- Step 3: Live Radar & In-Page PDF Viewer (#tab-content-synoptic, #pdf-modal-overlay, #pdf-viewer-modal)
- Step 4: ChatGPT Weather Co-Pilot (#chat-style-toggle, .chat-section, Natural vs Scientific, /api/ask)
- Step 5: Multi-Session Chat History (#session-select, #btn-new-chat, #chat-feed, localStorage persistence)
- Fullscreen-safe z-index (>99999) and responsive layout in tutorial.css
"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from hacksgiving_agent.agent import BarometricUncleAgent
from hacksgiving_agent.atmos import LocationTarget
from hacksgiving_agent.connectors import GatewayConfig
from hacksgiving_agent.server import create_app


def create_mock_client(tmp_path: Path) -> TestClient:
    """Create a FastAPI test client backed by a mock agent."""
    config = GatewayConfig(mock_mode=True)
    agent = BarometricUncleAgent(
        config=config,
        targets=[
            LocationTarget(name="Denver Front Range", lat=39.7392, lon=-104.9903, purpose="research")
        ],
        state_dir=tmp_path,
    )
    return TestClient(create_app(agent=agent))


def test_static_tutorial_js_served_and_5_steps_structure(tmp_path: Path) -> None:
    """Verify tutorial.js static asset contains all 5 steps and Earth2Tutorial API."""
    client = create_mock_client(tmp_path)
    resp = client.get("/static/tutorial.js")
    assert resp.status_code == 200
    assert "javascript" in resp.headers["content-type"].lower()
    text = resp.text

    # Global namespace export
    assert "window.Earth2Tutorial" in text
    assert "start" in text
    assert "goTo" in text
    assert "next" in text
    assert "prev" in text
    assert "skip" in text
    assert "updateSpotlight" in text

    # Step 1: 12ms Server
    assert "1. Instant 12ms Cloud Server" in text
    assert "12 ms" in text
    assert ".hud-grid" in text
    assert "/api/architecture" in text

    # Step 2: 3D Globe & Fullscreen Side Chat
    assert "2. 3D Globe & Fullscreen Side Chat" in text
    assert "#globe-side-chat" in text
    assert "#globe-hero-card" in text
    assert "toggleSideChat" in text

    # Step 3: Radar & In-Page PDF Viewer
    assert "3. Live Radar & In-Page PDF Viewer" in text
    assert "#pdf-modal-overlay" in text or "#pdf-viewer-modal" in text
    assert "synoptic" in text
    assert "switchArtifactTab" in text

    # Step 4: ChatGPT Weather Co-Pilot
    assert "4. ChatGPT Weather Co-Pilot" in text
    assert ".chat-section" in text
    assert "#chat-style-toggle" in text
    assert "Natural (Everyday)" in text
    assert "Scientific (Sounding)" in text
    assert "/api/ask" in text

    # Step 5: Multi-Session Chat History
    assert "5. Multi-Session Chat History" in text
    assert "localStorage" in text
    assert "#btn-new-chat" in text or "New Chat" in text
    assert "#chat-feed" in text or ".chat-history" in text


def test_static_tutorial_css_fullscreen_safe_and_responsive(tmp_path: Path) -> None:
    """Verify tutorial.css contains fullscreen-safe z-index (>99999), responsive styling, and accessibility."""
    client = create_mock_client(tmp_path)
    resp = client.get("/static/tutorial.css")
    assert resp.status_code == 200
    assert "css" in resp.headers["content-type"].lower()
    css = resp.text

    # Fullscreen-safe z-index check: globe fullscreen is 99999, tutorial must be > 99999
    # bug-auditor raised these to 100005/100006 to clear Quick Places; check > 100000
    import re
    zindices = [int(m) for m in re.findall(r"z-index:\s*(\d+)", css)]
    assert any(z > 99999 for z in zindices), f"No z-index > 99999 found in tutorial.css: {zindices}"

    # Spotlight pulse animation
    assert "@keyframes e2sSpotlightPulse" in css
    assert "e2s-tour-spotlight" in css

    # Responsive mobile layout
    assert "@media (max-width: 640px)" in css
    assert "calc(100vw - 24px)" in css or "calc(100vw - 32px)" in css

    # Accessibility: reduced motion support
    assert "@media (prefers-reduced-motion: reduce)" in css

    # Step indicators and badges
    assert ".e2s-tour-step-pill" in css
    assert ".e2s-tour-tag" in css
    assert ".e2s-tour-dot" in css
    assert ".e2s-tour-live-box" in css


def test_server_html_contains_tutorial_and_target_anchors(tmp_path: Path) -> None:
    """Verify server dashboard HTML mounts tutorial assets and all spotlight anchor elements."""
    client = create_mock_client(tmp_path)
    resp = client.get("/")
    assert resp.status_code == 200
    html = resp.text

    # Tutorial asset tags
    assert "/static/tutorial.css" in html
    assert "/static/tutorial.js" in html
    assert 'id="btn-tour"' in html

    # Spotlight target anchors
    assert 'class="hud-grid"' in html
    assert 'id="globe-hero-card"' in html
    assert 'id="globe-side-chat"' in html
    assert 'id="btn-toggle-side-chat"' in html
    assert 'class="suite-card"' in html
    assert 'id="chat-style-toggle"' in html
    assert 'data-style="natural"' in html
    assert 'data-style="scientific"' in html
    assert 'class="chat-section"' in html
