# SPDX-FileCopyrightText: Copyright (c) 2024-2026 NVIDIA CORPORATION & AFFILIATES.
# SPDX-FileCopyrightText: All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Test relative vorticity, Rossby wave index, dynamic hypsometry, and visual artifact layout."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from hacksgiving_agent import dossier, geocoding, synoptic
from hacksgiving_agent.agent import BarometricUncleAgent
from hacksgiving_agent.atmos import (
    LocationTarget,
    compute_boiling_point_c,
    compute_surface_pressure_hypsometric,
)
from hacksgiving_agent.connectors import GatewayConfig
from hacksgiving_agent.server import create_app


def test_compute_relative_vorticity_shear() -> None:
    """Test relative vertical vorticity under cyclonic and anticyclonic shear."""
    u = np.zeros((11, 11))
    v = np.zeros((11, 11))
    for col in range(11):
        v[:, col] = (col - 5) * 5.0

    vort = synoptic.compute_relative_vorticity(u, v, dx_m=20000.0, dy_m=20000.0)
    assert vort > 0.0, f"Expected positive cyclonic vorticity, got {vort}"
    assert abs(vort - 25.0) < 1.0

    # Anticyclonic shear
    v_anti = -v
    vort_anti = synoptic.compute_relative_vorticity(u, v_anti, dx_m=20000.0, dy_m=20000.0)
    assert vort_anti < 0.0, f"Expected negative anticyclonic vorticity, got {vort_anti}"


def test_compute_relative_vorticity_dimension_guard() -> None:
    """Verify vorticity calculation handles malformed, empty, or 1D arrays gracefully."""
    assert synoptic.compute_relative_vorticity([], []) == 0.0
    assert synoptic.compute_relative_vorticity([[1.0]], [[2.0]]) == 0.0
    assert synoptic.compute_relative_vorticity(np.zeros((3, 3)), np.zeros((3, 4))) == 0.0


def test_compute_rossby_wave_index_bounds() -> None:
    """Test Rossby wave index strictly between 0 and 100 for zonal and meridional flows."""
    u_zonal = np.full((11, 11), 30.0)
    v_zonal = np.zeros((11, 11))
    idx_zonal = synoptic.compute_rossby_wave_index(u_zonal, v_zonal)
    assert idx_zonal == 0.0

    u_merid = np.zeros((11, 11))
    v_merid = np.full((11, 11), 25.0)
    idx_merid = synoptic.compute_rossby_wave_index(u_merid, v_merid)
    assert idx_merid == 100.0

    idx_mixed = synoptic.compute_rossby_wave_index(u_zonal, v_merid)
    assert 0.0 < idx_mixed < 100.0

    assert synoptic.compute_rossby_wave_index(np.zeros((5, 5)), np.zeros((5, 5))) == 0.0


def test_synoptic_grid_includes_vorticity_and_rossby() -> None:
    """Verify SynopticGrid dataclass and serialization include vorticity and Rossby wave metrics."""
    grid = synoptic.fetch_synoptic_tensor(lat=39.7392, lon=-104.9903, mock=True)
    assert hasattr(grid, "relative_vorticity_1e5_per_s")
    assert hasattr(grid, "rossby_wave_index")

    d = grid.to_dict()
    assert "relative_vorticity_1e5_per_s" in d
    assert "rossby_wave_index" in d
    assert isinstance(d["relative_vorticity_1e5_per_s"], float)
    assert isinstance(d["rossby_wave_index"], float)


def test_dynamic_hypsometric_hud_math() -> None:
    """Verify dynamic hypsometric reduction across extreme planetary elevations."""
    # Sea Level (0m)
    p_sea = compute_surface_pressure_hypsometric(1013.25, 0.0, 15.0)
    assert abs(p_sea - 1013.25) < 0.1
    assert abs(compute_boiling_point_c(p_sea) - 100.0) < 0.2

    # Denver Front Range (1609m)
    p_denver = compute_surface_pressure_hypsometric(1013.25, 1609.0, 10.0)
    assert 825.0 < p_denver < 845.0
    boil_denver = compute_boiling_point_c(p_denver)
    assert 94.0 < boil_denver < 95.5

    # Mount Everest (8848.86m)
    p_everest = compute_surface_pressure_hypsometric(1013.25, 8848.86, -20.0)
    assert 300.0 < p_everest < 355.0
    boil_everest = compute_boiling_point_c(p_everest)
    assert 68.0 < boil_everest < 74.0


def test_reticle_title_clamping_and_formatting() -> None:
    """Verify render_orbital_reticle_svg clamps long titles and preserves valid SVG XML."""
    long_name = "Extremely Long Meteorological Research Observatory Over The Central Eurasian Steppe"
    svg = dossier.render_orbital_reticle_svg(
        name=long_name,
        lat=48.1234,
        lon=82.5678,
        elevation_m=2450.0,
        provenance_cycle="GFS-0.25-TEST",
    )
    assert "<svg" in svg and "</svg>" in svg
    assert "ARTIFACT 3" in svg
    assert "48.1234°N" in svg
    assert "82.5678°E" in svg
    assert "2450.0 m MSL" in svg
    assert "…" in svg, "Expected long name to be truncated with ellipsis"


def test_sounding_svg_header_spacing() -> None:
    """Verify render_sounding_svg formats title and subtitle on separate vertical lines."""
    profile = dossier.compute_sounding_profile(
        elevation_m=8848.86,
        msl_hpa=1013.25,
        temp_c=-15.0,
        center_name="Mount Everest (Sagarmatha)",
    )
    svg = dossier.render_sounding_svg(profile)
    assert "<svg" in svg and "</svg>" in svg
    assert 'y="24"' in svg, "Expected title at y=24"
    assert 'y="44"' in svg, "Expected subtitle at y=44"
    assert "SFC" in svg
    assert "FREEZING" in svg


def test_anomaly_criteria_validity() -> None:
    """Verify anomaly resolution for all supported criteria."""
    for crit in ("deepest_low", "strongest_wind", "thermal_gradient"):
        loc = geocoding.find_global_atmospheric_anomaly(crit)
        assert loc.name
        assert -90.0 <= loc.lat <= 90.0
        assert -180.0 <= loc.lon <= 180.0
        assert loc.metadata.get("criterion") == crit


def test_geocoding_antoine_boiling_range() -> None:
    """Verify Antoine boiling point calculation across reasonable physical bounds."""
    for elev in [0.0, 500.0, 1609.0, 3000.0, 5000.0, 8848.86]:
        p = compute_surface_pressure_hypsometric(1013.25, elev, 15.0)
        b = compute_boiling_point_c(p)
        assert 65.0 <= b <= 101.0


def test_generate_synoptic_map_png_returns_png_bytes() -> None:
    """Verify in-memory PNG generation produces a valid PNG binary stream."""
    grid = synoptic.fetch_synoptic_tensor(lat=39.7392, lon=-104.9903, mock=True)
    png_bytes = dossier._generate_synoptic_map_png(grid)
    assert isinstance(png_bytes, bytes)
    assert len(png_bytes) > 1000
    assert png_bytes[:8] == b"\x89PNG\r\n\x1a\n", "Expected PNG magic header bytes"


def test_generate_sounding_png_returns_png_bytes() -> None:
    """Verify sounding profile PNG generation produces valid PNG binary bytes."""
    profile = dossier.compute_sounding_profile(
        elevation_m=1609.0,
        msl_hpa=1015.0,
        temp_c=12.0,
        center_name="Denver Front Range",
    )
    png_bytes = dossier._generate_sounding_png(profile)
    assert isinstance(png_bytes, bytes)
    assert len(png_bytes) > 1000
    assert png_bytes[:8] == b"\x89PNG\r\n\x1a\n", "Expected PNG magic header bytes"


def test_sounding_profile_levels_monotonicity() -> None:
    """Verify vertical sounding levels feature monotonically increasing altitudes and decreasing pressures."""
    profile = dossier.compute_sounding_profile(
        elevation_m=375.0,
        msl_hpa=1020.0,
        temp_c=8.0,
        center_name="Geneva CERN",
    )
    assert len(profile.levels) >= 5
    alts = [lvl["altitude_m"] for lvl in profile.levels]
    pressures = [lvl["pressure_hpa"] for lvl in profile.levels]

    assert alts == sorted(alts), "Altitudes must increase monotonically"
    assert pressures == sorted(pressures, reverse=True), "Pressures must decrease monotonically with altitude"


def test_reticle_svg_corner_brackets_margins() -> None:
    """Verify corner framing brackets in reticle SVG sit cleanly in margins."""
    svg = dossier.render_orbital_reticle_svg(
        name="Tokyo Metropolitan",
        lat=35.6762,
        lon=139.6503,
        elevation_m=40.0,
    )
    assert "M 10 26 L 10 10 L 26 10" in svg or "M 18 36 L 18 18 L 36 18" in svg
    assert "35.6762°N" in svg
    assert "139.6503°E" in svg
    assert "40.0 m MSL" in svg


def test_geocoding_lookup_caching_and_gazetteer() -> None:
    """Verify gazetteer instant resolution for iconic research observatories."""
    for query, expected_country in [
        ("everest", "Nepal / China"),
        ("geneva", "Switzerland / France"),
        ("reykjavik", "Iceland"),
        ("patagonia", "Argentina / Chile"),
        ("washington", "United States"),
    ]:
        res = geocoding.resolve_location(query)
        assert res.elevation_m > 0.0 or query == "reykjavik"
        assert query in res.display_name.lower() or res.country == expected_country


def test_synoptic_grid_serializes_clean_json() -> None:
    """Verify complete SynopticGrid dictionary serializes cleanly into standard JSON without type errors."""
    grid = synoptic.fetch_synoptic_tensor(lat=27.9881, lon=86.9250, mock=True)
    d = grid.to_dict()
    serialized = json.dumps(d)
    assert len(serialized) > 500
    deserialized = json.loads(serialized)
    assert deserialized["relative_vorticity_1e5_per_s"] == grid.relative_vorticity_1e5_per_s
    assert deserialized["rossby_wave_index"] == grid.rossby_wave_index


def test_vorticity_units_scale_order_of_magnitude() -> None:
    """Verify synoptic vorticity calculations scale correctly for planetary mesoscale systems."""
    u = np.zeros((11, 11))
    v = np.zeros((11, 11))
    dx = 30000.0
    dy = 30000.0
    for col in range(11):
        v[:, col] = col * 3.0

    vort = synoptic.compute_relative_vorticity(u, v, dx_m=dx, dy_m=dy)
    assert 5.0 <= vort <= 15.0


def test_compute_sounding_profile_below_sea_level() -> None:
    """Verify sounding profile handles below-sea-level depressions (e.g. Dead Sea, Death Valley)."""
    profile = dossier.compute_sounding_profile(
        elevation_m=-414.0,
        msl_hpa=1013.25,
        temp_c=30.0,
        center_name="Dead Sea Depression",
    )
    assert profile.surface_pressure_hpa > 1013.25, "Depression surface pressure must exceed MSL"
    assert profile.boiling_point_c > 100.0


def test_rossby_wave_index_symmetric_flow() -> None:
    """Verify Rossby index under equal zonal and meridional components (45 degree flow)."""
    u = np.full((11, 11), 15.0)
    v = np.full((11, 11), 15.0)
    idx = synoptic.compute_rossby_wave_index(u, v)
    assert abs(idx - 70.7) < 0.5


def test_geocoding_empty_and_whitespace_safe() -> None:
    """Verify geocoding empty or blank string raises ValueError."""
    with pytest.raises(ValueError, match="Location query cannot be empty"):
        geocoding.resolve_location("")
    with pytest.raises(ValueError, match="Location query cannot be empty"):
        geocoding.resolve_location("   ")


def test_api_ask_zero_400_when_llm_connection_unset(tmp_path: Path) -> None:
    """Verify /api/ask returns HTTP 200 with dynamic answers when llm_connection_id is unset and mock_mode=False."""
    config = GatewayConfig(
        llm_connection_id="",
        github_connection_id="",
        github_repo="",
        mock_mode=False,
    )
    agent = BarometricUncleAgent(
        config=config,
        targets=[LocationTarget(name="Denver", lat=39.7392, lon=-104.9903, purpose="research")],
        state_dir=tmp_path,
        mock_atmos=True,
    )
    client = TestClient(create_app(agent=agent))

    resp_tokyo = client.post("/api/ask", json={"question": "What is the weather in Tokyo?"})
    assert resp_tokyo.status_code == 200
    data_tokyo = resp_tokyo.json()
    assert data_tokyo["reply"]["answer"]

    resp_compare = client.post("/api/ask", json={"question": "Compare storm risk in Miami vs Denver"})
    assert resp_compare.status_code == 200
    data_compare = resp_compare.json()
    assert data_compare["reply"]["answer"]
    assert data_tokyo["reply"]["answer"] != data_compare["reply"]["answer"]


def test_static_earth_map_png_served(tmp_path: Path) -> None:
    """Verify GET /static/earth_map.png returns HTTP 200 with image/png and valid PNG bytes."""
    config = GatewayConfig(mock_mode=True)
    agent = BarometricUncleAgent(
        config=config,
        targets=[LocationTarget(name="Denver", lat=39.7392, lon=-104.9903, purpose="research")],
        state_dir=tmp_path,
        mock_atmos=True,
    )
    client = TestClient(create_app(agent=agent))

    resp = client.get("/static/earth_map.png")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("image/png")
    assert resp.content[:8] == b"\x89PNG\r\n\x1a\n"
    assert len(resp.content) > 50_000


def test_api_architecture_proof(tmp_path: Path) -> None:
    """Verify GET /api/architecture returns live telemetry proof connecting Sprites to Earth2Studio."""
    config = GatewayConfig(mock_mode=True)
    agent = BarometricUncleAgent(
        config=config,
        targets=[LocationTarget(name="Denver", lat=39.7392, lon=-104.9903, purpose="research")],
        state_dir=tmp_path,
        mock_atmos=True,
    )
    client = TestClient(create_app(agent=agent))

    resp = client.get("/api/architecture")
    assert resp.status_code == 200
    data = resp.json()
    assert "runtime" in data
    assert "gateway" in data
    assert "pipeline" in data
    assert data["runtime"]["pytorch_earth2studio_warm"] is True
    assert data["gateway"]["zero_secrets_verified"] is True
    assert len(data["pipeline"]) == 4


def test_static_earth_map_jpg_served(tmp_path: Path) -> None:
    """Verify GET /static/earth_map.jpg returns HTTP 200 with image/jpeg and real satellite texture bytes."""
    config = GatewayConfig(mock_mode=True)
    agent = BarometricUncleAgent(
        config=config,
        targets=[LocationTarget(name="Denver", lat=39.7392, lon=-104.9903, purpose="research")],
        state_dir=tmp_path,
        mock_atmos=True,
    )
    client = TestClient(create_app(agent=agent))

    resp = client.get("/static/earth_map.jpg")
    assert resp.status_code == 200
    assert "jpeg" in resp.headers["content-type"].lower() or "jpg" in resp.headers["content-type"].lower()
    assert resp.content[:3] == b"\xff\xd8\xff", "Expected JPEG SOI marker"
    assert len(resp.content) > 1_000_000


def test_static_architecture_svg_served(tmp_path: Path) -> None:
    """Verify GET /static/architecture.svg returns HTTP 200 with SVG vector diagram."""
    config = GatewayConfig(mock_mode=True)
    agent = BarometricUncleAgent(
        config=config,
        targets=[LocationTarget(name="Denver", lat=39.7392, lon=-104.9903, purpose="research")],
        state_dir=tmp_path,
        mock_atmos=True,
    )
    client = TestClient(create_app(agent=agent))

    resp = client.get("/static/architecture.svg")
    assert resp.status_code == 200
    assert "svg" in resp.headers["content-type"].lower()
    text = resp.text
    assert "<svg" in text
    assert 'viewBox="0 0 960 200"' in text
    assert "Earth2Studio" in text


def test_static_tutorial_assets_served(tmp_path: Path) -> None:
    """Verify GET /static/tutorial.js and GET /static/tutorial.css return HTTP 200 with expected assets."""
    config = GatewayConfig(mock_mode=True)
    agent = BarometricUncleAgent(
        config=config,
        targets=[LocationTarget(name="Denver", lat=39.7392, lon=-104.9903, purpose="research")],
        state_dir=tmp_path,
        mock_atmos=True,
    )
    client = TestClient(create_app(agent=agent))

    resp_js = client.get("/static/tutorial.js")
    assert resp_js.status_code == 200
    assert "javascript" in resp_js.headers["content-type"].lower()
    assert "Earth2Tutorial" in resp_js.text

    resp_css = client.get("/static/tutorial.css")
    assert resp_css.status_code == 200
    assert "css" in resp_css.headers["content-type"].lower()
    assert "e2s-" in resp_css.text


def test_dashboard_fullscreen_and_tour_integration(tmp_path: Path) -> None:
    """Verify GET / contains fullscreen handlers and Guided Tour launcher."""
    config = GatewayConfig(mock_mode=True)
    agent = BarometricUncleAgent(
        config=config,
        targets=[LocationTarget(name="Denver", lat=39.7392, lon=-104.9903, purpose="research")],
        state_dir=tmp_path,
        mock_atmos=True,
    )
    client = TestClient(create_app(agent=agent))

    resp = client.get("/")
    assert resp.status_code == 200
    html = resp.text
    assert "toggleFullscreen" in html
    assert "Earth2Tutorial" in html
    assert "Guided Tour" in html
    assert "globe-side-chat" in html
    assert "side-chat-feed" in html
    assert "side-chat-input" in html
    assert "btn-toggle-side-chat" in html
    assert "toggleSideChat" in html
    assert "setupSideChatSync" in html


def test_api_card_latest_svg_on_fresh_server(tmp_path: Path) -> None:
    """Verify GET /api/card/latest.svg returns 200 on a fresh server with empty history and unset llm_connection_id."""
    config = GatewayConfig(
        llm_connection_id="",
        github_connection_id="",
        github_repo="",
        mock_mode=False,
    )
    agent = BarometricUncleAgent(
        config=config,
        targets=[LocationTarget(name="Denver", lat=39.7392, lon=-104.9903, purpose="research")],
        state_dir=tmp_path,
        mock_atmos=True,
    )
    assert len(agent.history) == 0

    client = TestClient(create_app(agent=agent))
    resp = client.get("/api/card/latest.svg")
    assert resp.status_code == 200
    assert "image/svg+xml" in resp.headers["content-type"]
    assert "<svg" in resp.text



