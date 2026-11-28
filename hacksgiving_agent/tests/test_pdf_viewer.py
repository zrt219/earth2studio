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

"""Unit and integration tests for In-Page Interactive PDF Research Dossier Viewer."""

from __future__ import annotations

import io
from pathlib import Path

import pypdf
from fastapi.testclient import TestClient

from hacksgiving_agent.agent import BarometricUncleAgent
from hacksgiving_agent.connectors import GatewayConfig
from hacksgiving_agent.server import create_app


def _make_test_agent(tmp_path: Path) -> BarometricUncleAgent:
    config = GatewayConfig(
        mock_mode=True, llm_connection_id="mock-llm", github_connection_id="mock-gh"
    )
    return BarometricUncleAgent(config=config, state_dir=tmp_path, mock_atmos=True)


def test_api_reports_view_pdf_inline_disposition(tmp_path: Path) -> None:
    """Verify GET /api/reports/view.pdf returns inline disposition without triggering forced file download."""
    agent = _make_test_agent(tmp_path)
    client = TestClient(create_app(agent=agent))

    resp = client.get("/api/reports/view.pdf?target=denver")
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "application/pdf"
    assert "inline" in resp.headers["content-disposition"].lower()
    assert "attachment" not in resp.headers["content-disposition"].lower()
    assert (
        'filename="Earth2Sprite_Dossier_denver.pdf"'
        in resp.headers["content-disposition"]
    )
    assert resp.content.startswith(b"%PDF-")

    # Verify 2-page publication grade structure
    reader = pypdf.PdfReader(io.BytesIO(resp.content))
    assert len(reader.pages) == 2
    page1_text = reader.pages[0].extract_text()
    assert "EARTH2SPRITE" in page1_text
    page2_text = reader.pages[1].extract_text()
    assert (
        "MicroVM" in page2_text
        or "Sounding" in page2_text
        or "Standard Atmosphere" in page2_text
    )


def test_api_reports_download_pdf_disposition_flag(tmp_path: Path) -> None:
    """Verify /api/reports/download.pdf supports explicit inline vs attachment disposition."""
    agent = _make_test_agent(tmp_path)
    client = TestClient(create_app(agent=agent))

    # Explicit inline
    resp_inline = client.get(
        "/api/reports/download.pdf?target=tokyo&disposition=inline"
    )
    assert resp_inline.status_code == 200
    assert "inline" in resp_inline.headers["content-disposition"].lower()
    assert "attachment" not in resp_inline.headers["content-disposition"].lower()
    assert (
        'filename="Earth2Sprite_Dossier_tokyo.pdf"'
        in resp_inline.headers["content-disposition"]
    )

    # Default attachment for download button
    resp_attach = client.get("/api/reports/download.pdf?target=tokyo")
    assert resp_attach.status_code == 200
    assert "attachment" in resp_attach.headers["content-disposition"].lower()
    assert (
        'filename="Earth2Sprite_Dossier_tokyo.pdf"'
        in resp_attach.headers["content-disposition"]
    )


def test_api_reports_dossier_includes_pdf_view_metadata(tmp_path: Path) -> None:
    """Verify /api/reports/dossier exposes both download and in-page viewing endpoints."""
    agent = _make_test_agent(tmp_path)
    client = TestClient(create_app(agent=agent))

    resp = client.get("/api/reports/dossier?target=denver")
    assert resp.status_code == 200
    data = resp.json()
    artifacts = data.get("artifacts", {})
    assert "pdf_dossier" in artifacts
    assert "pdf_view" in artifacts
    assert artifacts["pdf_view"] == "/api/reports/view.pdf?target=denver"
    assert artifacts["pdf_dossier"] == "/api/reports/download.pdf?target=denver"


def test_dashboard_html_contains_pdf_viewer_components(tmp_path: Path) -> None:
    """Verify GET / dashboard HTML contains all required in-page PDF viewer DOM elements and controls."""
    agent = _make_test_agent(tmp_path)
    client = TestClient(create_app(agent=agent))

    resp = client.get("/")
    assert resp.status_code == 200
    html = resp.text

    # Tab navigation and content
    assert 'id="tab-btn-pdf"' in html
    assert 'id="tab-content-pdf"' in html
    assert 'id="pdf-tab-viewer-container"' in html
    assert 'id="pdf-toolbar-tab"' in html

    # Modal viewer overlay & container
    assert 'id="pdf-modal-overlay"' in html
    assert 'id="pdf-viewer-modal"' in html
    assert 'id="pdf-viewer-container"' in html
    assert 'id="pdf-toolbar"' in html
    assert 'id="pdf-viewport"' in html
    assert 'id="btn-pdf-close"' in html

    # Embedded iframe in modal
    assert 'id="pdf-modal-iframe"' in html
    assert "<iframe" in html
    assert "/api/reports/view.pdf?target=" in html

    # Launch buttons with 'View 2-Page PDF Report' text
    assert 'id="btn-open-pdf-viewer"' in html
    assert 'id="btn-open-pdf-viewer-cta"' in html
    assert "View 2-Page PDF Report" in html
    assert "openPdfViewerModal()" in html

    # Toolbar controls: Zoom, Page fit, Fullscreen, and Download
    assert 'id="btn-pdf-zoom-in"' in html
    assert 'id="btn-pdf-zoom-out"' in html
    assert 'id="btn-pdf-zoom-reset"' in html
    assert 'id="pdf-zoom-level"' in html
    assert 'id="btn-pdf-fit-width"' in html
    assert 'id="btn-pdf-fit-page"' in html
    assert 'id="btn-pdf-fullscreen-tab"' in html or 'id="btn-pdf-modal-fs"' in html
    assert 'id="btn-pdf-download"' in html
    assert 'id="btn-pdf-prev"' in html
    assert 'id="btn-pdf-next"' in html
    assert 'id="pdf-page-num"' in html

    # Engine script integration
    assert "pdf.min.js" in html
    assert "InPagePdfViewer" in html
    assert "window.pdfViewer" in html
    assert "window.openPdfViewer" in html


def test_pdf_view_multiple_targets(tmp_path: Path) -> None:
    """Verify in-page PDF view endpoint works across diverse geographic presets."""
    agent = _make_test_agent(tmp_path)
    client = TestClient(create_app(agent=agent))

    for target in ["tokyo", "everest", "geneva"]:
        resp = client.get(f"/api/reports/view.pdf?target={target}")
        assert resp.status_code == 200
        assert resp.headers["content-type"] == "application/pdf"
        assert "inline" in resp.headers["content-disposition"].lower()
        assert len(resp.content) > 10000
