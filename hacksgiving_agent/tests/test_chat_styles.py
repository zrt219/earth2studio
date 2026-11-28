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

"""Unit tests for natural ChatGPT-style vs scientific conversational styles."""

from __future__ import annotations

import json
from pathlib import Path

from hacksgiving_agent.agent import BarometricUncleAgent
from hacksgiving_agent.connectors import GatewayConfig, LLMConnectorClient


def test_connectors_style_natural_chatgpt_style() -> None:
    """Verify connectors produce warm, plain-English ChatGPT-style responses for style='natural'."""
    cfg = GatewayConfig(llm_provider="openrouter", llm_connection_id="", mock_mode=False)
    client = LLMConnectorClient(cfg)

    tokyo_prompt = (
        "Location Telemetry:\n"
        "- Tokyo [query_target]: temp=16.5C, wind=7.2m/s, msl=1014.0hPa, 6h_delta=+0.5hPa, elev=40.0m, boil=100.2C, risk=18.0/100 (LOW)\n"
        "Synoptic Kinematics:\n"
        "- Tokyo: vorticity=2.4, rossby=34.0\n"
        "QUESTION: What is the weather in Tokyo?"
    )
    raw = client.synthesize_local_response("CONVERSATIONAL", tokyo_prompt, style="natural")
    data = json.loads(raw)

    assert "Tokyo" in data["answer"]
    assert "16.5°C" in data["answer"]
    assert "62°F" in data["answer"]
    # Natural style must not contain raw equation jargon
    assert "Antoine" not in data["answer"]
    assert "hypsometric" not in data["answer"].lower()
    assert "vorticity" not in data["answer"].lower()
    # Verdict should be human-friendly, not an all-caps slash-separated code
    assert "Tokyo" in data["verdict"]
    assert "//" not in data["verdict"]


def test_connectors_style_scientific_depth() -> None:
    """Verify connectors retain rigorous scientific metrics when style='scientific'."""
    cfg = GatewayConfig(llm_provider="openrouter", llm_connection_id="", mock_mode=False)
    client = LLMConnectorClient(cfg)

    tokyo_prompt = (
        "Location Telemetry:\n"
        "- Tokyo [query_target]: temp=16.5C, wind=7.2m/s, msl=1014.0hPa, 6h_delta=+0.5hPa, elev=40.0m, boil=100.2C, risk=18.0/100 (LOW)\n"
        "Synoptic Kinematics:\n"
        "- Tokyo: grad=1.12, adv=+0.10, vorticity=2.4, rossby=34.0\n"
        "QUESTION: What is the weather in Tokyo?"
    )
    raw = client.synthesize_local_response("SCIENTIFIC", tokyo_prompt, style="scientific")
    data = json.loads(raw)

    assert "Tokyo" in data["answer"]
    assert "MSL 1014.0 hPa" in data["answer"]
    assert "Pressure gradient" in data["answer"]
    assert "OBSERVATION ACTIVE // TOKYO" in data["verdict"]


def test_connectors_comparison_natural_vs_scientific() -> None:
    """Compare Miami vs Denver in both natural and scientific styles."""
    cfg = GatewayConfig(llm_provider="openrouter", llm_connection_id="", mock_mode=False)
    client = LLMConnectorClient(cfg)

    compare_prompt = (
        "Location Telemetry:\n"
        "- Miami [query_target]: temp=27.8C, wind=11.4m/s, msl=1006.5hPa, 6h_delta=-2.8hPa, elev=2.0m, boil=99.8C, risk=32.0/100 (LOW)\n"
        "- Denver [query_target]: temp=6.1C, wind=14.8m/s, msl=1019.2hPa, 6h_delta=+1.2hPa, elev=1609.0m, boil=94.6C, risk=48.0/100 (ELEVATED)\n"
        "Synoptic Kinematics:\n"
        "- Miami: vorticity=6.8, rossby=62.5\n"
        "QUESTION: Compare storm risk in Miami vs Denver"
    )

    raw_nat = client.synthesize_local_response("CONVERSATIONAL", compare_prompt, style="natural")
    data_nat = json.loads(raw_nat)
    assert "Miami" in data_nat["answer"]
    assert "Denver" in data_nat["answer"]
    assert "27.8°C (82°F)" in data_nat["answer"]
    assert "6.1°C (43°F)" in data_nat["answer"]
    assert "calmer" in data_nat["answer"].lower() or "pleasant" in data_nat["answer"].lower()
    assert "calmer & milder" in data_nat["verdict"].lower()

    raw_sci = client.synthesize_local_response("SCIENTIFIC", compare_prompt, style="scientific")
    data_sci = json.loads(raw_sci)
    assert "Miami" in data_sci["answer"]
    assert "Denver" in data_sci["answer"]
    assert "MSL 1006.5 hPa" in data_sci["answer"]
    assert "COMPARATIVE ANALYSIS" in data_sci["verdict"]


def test_agent_ask_uncle_natural_and_scientific(tmp_path: Path) -> None:
    """Verify BarometricUncleAgent.ask_uncle respects style parameter."""
    cfg = GatewayConfig(mock_mode=True)
    agent = BarometricUncleAgent(config=cfg, state_dir=tmp_path, mock_atmos=True)

    turn_nat = agent.ask_uncle("What is the weather in Tokyo?", style="natural")
    assert turn_nat["style"] == "natural"
    assert "Tokyo" in turn_nat["answer"]
    assert "°F" in turn_nat["answer"]
    assert "//" not in turn_nat["verdict"]

    turn_sci = agent.ask_uncle("What is the weather in Tokyo?", style="scientific")
    assert turn_sci["style"] == "scientific"
    assert "Tokyo" in turn_sci["answer"]
    assert "OBSERVATION ACTIVE" in turn_sci["verdict"] or "MSL" in turn_sci["answer"]


def test_agent_ask_uncle_turkey_frying_elevation(tmp_path: Path) -> None:
    """Verify turkey frying and elevation questions produce friendly advice in natural mode."""
    cfg = GatewayConfig(mock_mode=True)
    agent = BarometricUncleAgent(config=cfg, state_dir=tmp_path, mock_atmos=True)

    turn_nat = agent.ask_uncle("Can I deep-fry a turkey in Denver?", style="natural")
    assert turn_nat["style"] == "natural"
    assert "Denver" in turn_nat["answer"]
    assert "turkey" in turn_nat["answer"].lower()
    # High-altitude frying advice should be plain English
    assert "Safe to Deep Fry" in turn_nat["verdict"] or "Caution" in turn_nat["verdict"]

    turn_sci = agent.ask_uncle("Can I deep-fry a turkey in Denver?", style="scientific")
    assert turn_sci["style"] == "scientific"
    assert "Antoine" in turn_sci["answer"] or "Hypsometric" in turn_sci["answer"]
    assert "THERMODYNAMIC SOUNDING" in turn_sci["verdict"]


def test_agent_ask_copilot_alias(tmp_path: Path) -> None:
    """Verify ask_copilot is a functional alias for ask_uncle."""
    cfg = GatewayConfig(mock_mode=True)
    agent = BarometricUncleAgent(config=cfg, state_dir=tmp_path, mock_atmos=True)

    turn = agent.ask_copilot("What is the weather in Tokyo?", style="natural")
    assert turn["question"] == "What is the weather in Tokyo?"
    assert turn["style"] == "natural"
    assert turn["answer"]
    assert turn["verdict"]
