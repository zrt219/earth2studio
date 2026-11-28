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

"""Unit and integration tests for Any-Location Geocoding, Anomaly Pinpointer, and PDF Dossier."""

from __future__ import annotations

import io
import xml.etree.ElementTree as ET
from pathlib import Path

import pypdf
import pytest
from fastapi.testclient import TestClient

from hacksgiving_agent.agent import BarometricUncleAgent
from hacksgiving_agent.connectors import GatewayConfig
from hacksgiving_agent.dossier import (
    compute_sounding_profile,
    generate_dossier_pdf,
    render_orbital_reticle_svg,
    render_sounding_svg,
)
from hacksgiving_agent.geocoding import (
    find_global_atmospheric_anomaly,
    parse_coordinates,
    resolve_elevation_m,
    resolve_location,
)
from hacksgiving_agent.server import create_app
from hacksgiving_agent.synoptic import fetch_synoptic_tensor
from hacksgiving_agent.tools import ToolRegistry


def _make_test_agent(tmp_path: Path) -> BarometricUncleAgent:
    config = GatewayConfig(mock_mode=True, llm_connection_id="mock-llm", github_connection_id="mock-gh")
    return BarometricUncleAgent(config=config, state_dir=tmp_path, mock_atmos=True)


def test_geocoding_gazetteer_lookup() -> None:
    """Gazetteer accurately resolves major iconic peaks, observatories, and research hubs."""
    # Mount Everest
    everest = resolve_location("Mount Everest", mock=True)
    assert "Everest" in everest.name
    assert pytest.approx(everest.lat, 0.01) == 27.9881
    assert pytest.approx(everest.lon, 0.01) == 86.9250
    assert everest.elevation_m > 8800.0
    assert everest.source == "gazetteer"

    # Mount Washington
    mwash = resolve_location("mount washington", mock=True)
    assert "Washington" in mwash.name
    assert pytest.approx(mwash.lat, 0.01) == 44.2706
    assert mwash.elevation_m > 1900.0

    # Tokyo
    tokyo = resolve_location("Tokyo", mock=True)
    assert "Tokyo" in tokyo.name
    assert pytest.approx(tokyo.lat, 0.01) == 35.6762
    assert pytest.approx(tokyo.lon, 0.01) == 139.6503

    # Patagonia Fitz Roy
    patagonia = resolve_location("Patagonia", mock=True)
    assert "Fitz Roy" in patagonia.name or "Patagonia" in patagonia.name
    assert patagonia.lat < 0.0  # Southern hemisphere

    # Empty query raises ValueError
    with pytest.raises(ValueError, match="empty"):
        resolve_location("   ")

    # Partial substring like "ton" must NOT falsely match "boston"
    ton_res = resolve_location("ton", mock=True)
    assert ton_res.source == "gazetteer_fallback"
    assert "Boston" not in ton_res.name

    # Unknown location in live mode (mock=False) raises LocationNotFoundError instead of falling back to Denver
    from hacksgiving_agent.geocoding import LocationNotFoundError
    with pytest.raises(LocationNotFoundError):
        resolve_location("xyz_nonexistent_place_99999", mock=False, timeout=0.01)


def test_coordinate_parsing() -> None:
    """Coordinate parser handles standard and directional lat/lon formats."""
    # Standard decimal comma
    c1 = parse_coordinates("39.7392, -104.9903")
    assert c1 is not None
    assert pytest.approx(c1[0], 0.0001) == 39.7392
    assert pytest.approx(c1[1], 0.0001) == -104.9903

    # Directional N/E
    c2 = parse_coordinates("27.9881 N, 86.9250 E")
    assert c2 is not None
    assert pytest.approx(c2[0], 0.0001) == 27.9881
    assert pytest.approx(c2[1], 0.0001) == 86.9250

    # Directional S/W
    c3 = parse_coordinates("49.2713S 73.0433W")
    assert c3 is not None
    assert pytest.approx(c3[0], 0.0001) == -49.2713
    assert pytest.approx(c3[1], 0.0001) == -73.0433

    # Explicit labels: lat: ..., lon: ...
    c4 = parse_coordinates("lat: 46.2044, lon: 6.1432")
    assert c4 is not None
    assert pytest.approx(c4[0], 0.0001) == 46.2044

    # Invalid string returns None
    assert parse_coordinates("not coordinates at all") is None


def test_resolve_elevation_heuristics() -> None:
    """Elevation resolver returns realistic values for alpine and maritime zones."""
    # Himalayas
    elev_him = resolve_elevation_m(28.0, 86.8, "Khumbu Ridge")
    assert elev_him >= 4500.0

    # Alps
    elev_alps = resolve_elevation_m(46.0, 7.5, "Swiss Alps")
    assert elev_alps >= 2000.0

    # Sea level
    elev_sea = resolve_elevation_m(0.0, 0.0, "Atlantic Ocean")
    assert elev_sea <= 100.0


def test_find_global_atmospheric_anomaly() -> None:
    """Anomaly pinpointer resolves planetary minima and maxima."""
    # Deepest low
    low = find_global_atmospheric_anomaly("deepest_low", mock=True)
    assert "Low" in low.name or "Trough" in low.name
    assert low.metadata.get("msl_hpa", 1000.0) < 970.0
    assert low.source == "anomaly_resolver"

    # Strongest wind
    wind = find_global_atmospheric_anomaly("strongest_wind", mock=True)
    assert "Jet" in wind.name or "Wind" in wind.name
    assert wind.metadata.get("wind_mps", 0.0) > 40.0

    # Thermal gradient / Chinook
    chinook = find_global_atmospheric_anomaly("thermal_gradient", mock=True)
    assert "Chinook" in chinook.name or "Ridge" in chinook.name
    assert chinook.metadata.get("chinook_index", 0.0) > 80.0


def test_sounding_profile_calculation() -> None:
    """Vertical thermodynamic sounding profile calculates hypsometric levels and lapse rates."""
    # Denver high-altitude sounding
    prof = compute_sounding_profile(
        elevation_m=1609.0,
        msl_hpa=1013.25,
        temp_c=15.0,
        center_name="Denver Test",
    )
    assert prof.surface_pressure_hpa < 850.0  # Hypsometric reduction at 1 mile high
    assert prof.boiling_point_c < 96.0  # Reduced boiling point at elevation
    assert prof.freezing_level_m is not None
    assert prof.freezing_level_m > prof.elevation_m
    assert len(prof.levels) >= 5

    # Lowest level matches ground elevation
    assert prof.levels[0]["altitude_m"] == prof.elevation_m

    # Higher levels have decreasing temperatures
    assert prof.levels[-1]["temp_c"] < prof.levels[0]["temp_c"]


def test_render_sounding_and_reticle_svg() -> None:
    """Artifact 2 (Sounding) and Artifact 3 (Reticle) render valid, well-formed SVGs."""
    prof = compute_sounding_profile(
        elevation_m=8848.86,
        msl_hpa=1013.0,
        temp_c=-20.0,
        center_name="Mount Everest",
    )
    sounding_svg = render_sounding_svg(prof)
    root_s = ET.fromstring(sounding_svg)
    assert root_s.tag.endswith("svg")
    assert "ARTIFACT 2" in sounding_svg
    assert "Mount Everest" in sounding_svg
    assert "FREEZING LEVEL" in sounding_svg

    reticle_svg = render_orbital_reticle_svg(
        name="Geneva CERN",
        lat=46.2044,
        lon=6.1432,
        elevation_m=375.0,
    )
    root_r = ET.fromstring(reticle_svg)
    assert root_r.tag.endswith("svg")
    assert "ARTIFACT 3" in reticle_svg
    assert "TARGET LOCKED" in reticle_svg
    assert "Geneva CERN" in reticle_svg


def test_publication_2page_pdf_generation() -> None:
    """PDF Dossier generator produces a publication-grade document with exactly 2 pages."""
    grid = fetch_synoptic_tensor(
        lat=39.7392,
        lon=-104.9903,
        location_name="Denver Front Range (Rockies)",
        elevation_m=1609.0,
        mock=True,
    )
    pdf_bytes = generate_dossier_pdf(
        target_name="Denver Front Range (Rockies)",
        synoptic_grid=grid,
        ai_briefing="Autonomous planetary research test briefing for Denver Front Range.",
        risk_level="ELEVATED",
    )
    assert pdf_bytes.startswith(b"%PDF-")
    assert len(pdf_bytes) > 20000  # Non-trivial PDF size

    # Verify exactly 2 pages via pypdf
    reader = pypdf.PdfReader(io.BytesIO(pdf_bytes))
    assert len(reader.pages) == 2

    # Verify key text is contained in extracted pages
    page1_text = reader.pages[0].extract_text()
    assert "EARTH2SPRITE" in page1_text
    assert "Denver Front Range" in page1_text
    assert "NVIDIA Earth2Studio" in page1_text

    page2_text = reader.pages[1].extract_text()
    assert "Standard Atmosphere" in page2_text or "Sounding" in page2_text
    assert "Fly.io Sprite MicroVM" in page2_text

    # Verify extremely long briefing is clamped and still generates exactly 2 pages
    long_briefing = (
        "Severe tropospheric anomaly scan: Active barometric low detected with steep pressure gradient. "
        * 20
    )
    pdf_long = generate_dossier_pdf(
        target_name="Denver Front Range (Rockies)",
        synoptic_grid=grid,
        ai_briefing=long_briefing,
        risk_level="SEVERE",
    )
    reader_long = pypdf.PdfReader(io.BytesIO(pdf_long))
    assert len(reader_long.pages) == 2


def test_new_api_endpoints_integration(tmp_path: Path) -> None:
    """FastAPI server routes for geocoding, anomaly, soundings, reticle, and PDF dossiers."""
    agent = _make_test_agent(tmp_path)
    app = create_app(agent=agent)
    client = TestClient(app)

    # 1. POST /api/geocode
    geo_resp = client.post("/api/geocode", json={"query": "Mount Everest"})
    assert geo_resp.status_code == 200
    geo_data = geo_resp.json()
    assert "Everest" in geo_data["name"]
    assert geo_data["elevation_m"] > 8800.0

    # Bad geocode
    bad_geo = client.post("/api/geocode", json={"query": ""})
    assert bad_geo.status_code == 400

    # 2. POST /api/anomaly
    anom_resp = client.post("/api/anomaly", json={"criterion": "strongest_wind"})
    assert anom_resp.status_code == 200
    anom_data = anom_resp.json()
    assert "Jet" in anom_data["name"] or "Wind" in anom_data["name"]

    # 3. GET /api/sounding.svg
    snd_resp = client.get("/api/sounding.svg?target=denver")
    assert snd_resp.status_code == 200
    assert "image/svg+xml" in snd_resp.headers["content-type"]
    assert "ARTIFACT 2" in snd_resp.text

    # 4. GET /api/reticle.svg
    ret_resp = client.get("/api/reticle.svg?target=tokyo")
    assert ret_resp.status_code == 200
    assert "image/svg+xml" in ret_resp.headers["content-type"]
    assert "ARTIFACT 3" in ret_resp.text

    # 5. GET /api/reports/download.pdf
    pdf_resp = client.get("/api/reports/download.pdf?target=denver")
    assert pdf_resp.status_code == 200
    assert pdf_resp.headers["content-type"] == "application/pdf"
    assert "attachment" in pdf_resp.headers["content-disposition"]
    assert pdf_resp.content.startswith(b"%PDF-")

    # 6. GET /api/reports/dossier
    dossier_resp = client.get("/api/reports/dossier?target=denver")
    assert dossier_resp.status_code == 200
    d_data = dossier_resp.json()
    assert "artifacts" in d_data
    assert "pdf_dossier" in d_data["artifacts"]


def test_tool_registry_routing_and_execution(tmp_path: Path) -> None:
    """ToolRegistry accurately dispatches new tools and agent attaches focused_location."""
    agent = _make_test_agent(tmp_path)
    tools = ToolRegistry(agent)

    # Tool: geocode_location
    geo = tools.geocode_location("Tokyo")
    assert "Tokyo" in geo["name"]

    # Tool: find_atmospheric_anomaly
    anom = tools.find_atmospheric_anomaly("deepest_low")
    assert "Low" in anom["name"] or "Trough" in anom["name"]

    # Tool: generate_research_dossier
    dossier = tools.generate_research_dossier("denver")
    assert dossier["status"] == "compiled"
    assert dossier["pdf_size_bytes"] > 10000

    # Conversational routing via ask_uncle
    q_anom = agent.ask_uncle("Where is the deepest low-pressure anomaly right now?")
    assert q_anom["focused_location"] is not None
    assert any(t["tool_name"] == "find_atmospheric_anomaly" for t in q_anom["tools_used"])
    assert not any(t["tool_name"] == "geocode_location" for t in q_anom["tools_used"])

    q_guide = agent.ask_uncle("Can you help me pinpoint what to research on Earth?")
    assert q_guide["focused_location"] is not None
    assert any(t["tool_name"] == "find_atmospheric_anomaly" for t in q_guide["tools_used"])

    q_geo = agent.ask_uncle("Geocode Mount Everest and pinpoint atmospheric risks")
    assert q_geo["focused_location"] is not None
    assert "Everest" in q_geo["focused_location"]["name"]
