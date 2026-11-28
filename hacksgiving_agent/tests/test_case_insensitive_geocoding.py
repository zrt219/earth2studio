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

"""Unit tests for 100% case-insensitive city recognition and location extraction."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from hacksgiving_agent.agent import BarometricUncleAgent
from hacksgiving_agent.connectors import GatewayConfig
from hacksgiving_agent.geocoding import (
    GAZETTEER,
    LocationNotFoundError,
    resolve_location,
)
from hacksgiving_agent.server import create_app


@pytest.fixture
def test_agent(tmp_path: Path) -> BarometricUncleAgent:
    """Fixture providing a mock BarometricUncleAgent with isolated state."""
    config = GatewayConfig(mock_mode=True, llm_connection_id="mock-llm", github_connection_id="mock-gh")
    return BarometricUncleAgent(
        config=config,
        state_dir=tmp_path / "agent_state",
        mock_atmos=True,
    )


def test_gazetteer_contains_major_global_cities() -> None:
    """Verify expanded 70+ city gazetteer contains key global hubs."""
    assert len(GAZETTEER) >= 70
    assert "miami" in GAZETTEER
    assert "berlin" in GAZETTEER
    assert "madrid" in GAZETTEER
    assert "rome" in GAZETTEER
    assert "tokyo" in GAZETTEER
    assert "sydney" in GAZETTEER
    assert "seattle" in GAZETTEER
    assert "los angeles" in GAZETTEER
    assert "chicago" in GAZETTEER
    assert "dubai" in GAZETTEER
    assert "cairo" in GAZETTEER
    assert "buenos aires" in GAZETTEER


@pytest.mark.parametrize(
    ("query", "expected_lat", "expected_lon"),
    [
        ("miami", 25.7617, -80.1918),
        ("MIAMI", 25.7617, -80.1918),
        ("Miami", 25.7617, -80.1918),
        ("mIaMi", 25.7617, -80.1918),
        ("  miami?  ", 25.7617, -80.1918),
        ("tokyo", 35.6762, 139.6503),
        ("TOKYO", 35.6762, 139.6503),
        ("Tokyo", 35.6762, 139.6503),
        ("berlin", 52.5200, 13.4050),
        ("BERLIN", 52.5200, 13.4050),
        ("Berlin", 52.5200, 13.4050),
        ("sydney", -33.8688, 151.2093),
        ("SYDNEY", -33.8688, 151.2093),
        ("weather in miami", 25.7617, -80.1918),
        ("WEATHER IN TOKYO", 35.6762, 139.6503),
    ],
)
def test_resolve_location_case_insensitivity(
    query: str,
    expected_lat: float,
    expected_lon: float,
) -> None:
    """Ensure resolve_location resolves identically regardless of casing or prepositions."""
    res = resolve_location(query, mock=True)
    assert abs(res.lat - expected_lat) < 0.01
    assert abs(res.lon - expected_lon) < 0.01
    assert res.source == "gazetteer"


def test_resolve_location_empty_and_not_found() -> None:
    """Verify empty query raises ValueError and non-existent query raises LocationNotFoundError."""
    with pytest.raises(ValueError, match="Location query cannot be empty"):
        resolve_location("   ")

    with pytest.raises(LocationNotFoundError):
        resolve_location("xyz_completely_unknown_city_99999", mock=False, timeout=0.01)


@pytest.mark.parametrize(
    ("question", "expected_candidate"),
    [
        ("weather in miami", "miami"),
        ("WEATHER IN MIAMI", "miami"),
        ("weather in Miami?", "miami"),
        ("miami", "miami"),
        ("MIAMI", "miami"),
        ("Miami", "miami"),
        ("tokyo", "tokyo"),
        ("TOKYO", "tokyo"),
        ("what is the weather in tokyo?", "tokyo"),
        ("tell me about the weather in BERLIN", "berlin"),
        ("how is the weather in Sydney?", "sydney"),
        ("is it raining in seattle?", "seattle"),
        ("will it snow in DENVER?", "denver"),
        ("tokyo vs miami", "tokyo"),
        ("BERLIN VERSUS TOKYO", "berlin"),
        ("MIAMI VS DENVER", "miami"),
    ],
)
def test_extract_location_candidates_case_insensitivity(
    test_agent: BarometricUncleAgent,
    question: str,
    expected_candidate: str,
) -> None:
    """Verify agent._extract_location_candidates catches cities in all casings."""
    candidates = test_agent._extract_location_candidates(question)
    assert len(candidates) >= 1
    lower_cands = [c.lower() for c in candidates]
    assert expected_candidate.lower() in lower_cands


def test_ask_uncle_case_insensitive_miami(test_agent: BarometricUncleAgent) -> None:
    """Verify ask_uncle correctly answers lowercase 'weather in miami' with dual units and focused location."""
    res = test_agent.ask_uncle("weather in miami", style="natural")
    assert "Miami" in res["answer"]
    assert res["focused_location"] is not None
    assert "Miami" in res["focused_location"]["name"]
    # Verify dual units
    assert "°C" in res["answer"] or "°F" in res["answer"]
    assert "m/s" in res["answer"] or "mph" in res["answer"]


def test_ask_uncle_case_insensitive_all_caps(test_agent: BarometricUncleAgent) -> None:
    """Verify ask_uncle correctly answers all-caps 'WEATHER IN TOKYO'."""
    res = test_agent.ask_uncle("WEATHER IN TOKYO", style="natural")
    assert "Tokyo" in res["answer"]
    assert res["focused_location"] is not None
    assert "Tokyo" in res["focused_location"]["name"]


def test_ask_uncle_standalone_lowercase_city(test_agent: BarometricUncleAgent) -> None:
    """Verify ask_uncle correctly handles single-word standalone query 'berlin'."""
    res = test_agent.ask_uncle("berlin", style="natural")
    assert "Berlin" in res["answer"]
    assert res["focused_location"] is not None
    assert "Berlin" in res["focused_location"]["name"]


def test_ask_uncle_standalone_uppercase_city(test_agent: BarometricUncleAgent) -> None:
    """Verify ask_uncle correctly handles single-word standalone query 'MIAMI'."""
    res = test_agent.ask_uncle("MIAMI", style="natural")
    assert "Miami" in res["answer"]
    assert res["focused_location"] is not None
    assert "Miami" in res["focused_location"]["name"]


def test_ask_copilot_case_insensitive_comparison(test_agent: BarometricUncleAgent) -> None:
    """Verify ask_copilot comparison handles 'tokyo vs miami'."""
    res = test_agent.ask_copilot("compare tokyo vs miami", style="natural")
    assert "Tokyo" in res["answer"]
    assert "Miami" in res["answer"]


def test_api_geocode_case_insensitivity(test_agent: BarometricUncleAgent) -> None:
    """Verify /api/geocode endpoint correctly resolves queries in lowercase, uppercase, and with punctuation."""
    app = create_app(test_agent)
    client = TestClient(app)

    # Lowercase
    res_lower = client.post("/api/geocode", json={"query": "miami"})
    assert res_lower.status_code == 200
    data_lower = res_lower.json()
    assert abs(data_lower["lat"] - 25.7617) < 0.01

    # Uppercase
    res_upper = client.post("/api/geocode", json={"query": "MIAMI"})
    assert res_upper.status_code == 200
    data_upper = res_upper.json()
    assert abs(data_upper["lat"] - 25.7617) < 0.01

    # With punctuation and prefix
    res_punct = client.post("/api/geocode", json={"query": "weather in Tokyo!"})
    assert res_punct.status_code == 200
    data_punct = res_punct.json()
    assert abs(data_punct["lat"] - 35.6762) < 0.01
