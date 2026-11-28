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

"""Unit tests for zero-secret Fly.io Sprites Connector gateway clients."""

from __future__ import annotations

import json

import httpx
import pytest

from hacksgiving_agent.connectors import (
    ConnectorAuditEntry,
    GatewayConfig,
    GitHubConnectorClient,
    LLMConnectorClient,
    verify_zero_secrets_in_env,
)

FORBIDDEN_AUTH_HEADERS = {"authorization", "x-api-key", "api-key"}


def _assert_no_auth_headers(request: httpx.Request) -> None:
    lower_headers = {k.lower(): v for k, v in request.headers.items()}
    found = FORBIDDEN_AUTH_HEADERS.intersection(lower_headers.keys())
    assert not found, f"Unexpected auth headers emitted: {found}"


def test_gateway_config_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SPRITES_GATEWAY_BASE", "https://api.sprites.dev/v1/gateway/")
    monkeypatch.setenv("SPRITES_LLM_PROVIDER", "OLLAMA")
    monkeypatch.setenv("SPRITES_LLM_CONNECTION_ID", "conn_ollama_123")
    monkeypatch.setenv("SPRITES_LLM_MODEL", "llama3.3:70b")
    monkeypatch.setenv("SPRITES_GITHUB_CONNECTION_ID", "conn_gh_456")
    monkeypatch.setenv("SPRITES_GITHUB_REPO", "octocat/bunker")
    monkeypatch.setenv("SPRITES_MOCK_MODE", "true")

    cfg = GatewayConfig.from_env()
    assert cfg.gateway_base == "https://api.sprites.dev/v1/gateway"
    assert cfg.llm_provider == "ollama"
    assert cfg.llm_connection_id == "conn_ollama_123"
    assert cfg.llm_model == "llama3.3:70b"
    assert cfg.github_connection_id == "conn_gh_456"
    assert cfg.github_repo == "octocat/bunker"
    assert cfg.mock_mode is True


def test_verify_zero_secrets_in_env_clean(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in (
        "OPENROUTER_API_KEY",
        "GITHUB_TOKEN",
        "GH_TOKEN",
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
        "OLLAMA_API_KEY",
        "SPRITES_API_KEY",
        "AWS_SECRET_ACCESS_KEY",
    ):
        monkeypatch.delenv(var, raising=False)

    result = verify_zero_secrets_in_env()
    assert result["zero_secrets"] is True
    assert result["leaked_vars"] == []
    assert "OPENROUTER_API_KEY" in result["checked_vars"]


def test_verify_zero_secrets_in_env_detects_leak(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-secret-value")
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_secret_value")

    result = verify_zero_secrets_in_env()
    assert result["zero_secrets"] is False
    assert "OPENROUTER_API_KEY" in result["leaked_vars"]
    assert "GITHUB_TOKEN" in result["leaked_vars"]
    assert "sk-or-secret-value" not in json.dumps(result)
    assert "ghp_secret_value" not in json.dumps(result)


def test_llm_openrouter_url_and_zero_auth_headers() -> None:
    seen_requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append(request)
        _assert_no_auth_headers(request)
        assert request.method == "POST"
        assert (
            str(request.url)
            == "https://api.sprites.dev/v1/gateway/openrouter/conn_or_99/api/v1/chat/completions"
        )
        payload = json.loads(request.content.decode("utf-8"))
        assert payload["model"] == "anthropic/claude-sonnet-4"
        assert payload["temperature"] == pytest.approx(0.4)
        assert payload["messages"] == [
            {"role": "system", "content": "You are Barometric Uncle."},
            {"role": "user", "content": "Check pressure."},
        ]
        return httpx.Response(
            200,
            json={
                "choices": [
                    {"message": {"role": "assistant", "content": "Barometer falling!"}}
                ]
            },
        )

    cfg = GatewayConfig(
        llm_provider="openrouter",
        llm_connection_id="conn_or_99",
        llm_model="anthropic/claude-sonnet-4",
    )
    client = LLMConnectorClient(cfg, transport=httpx.MockTransport(handler))
    reply = client.complete("You are Barometric Uncle.", "Check pressure.", temperature=0.4)

    assert reply == "Barometer falling!"
    assert len(seen_requests) == 1
    assert len(client.audit_log) == 1
    entry = client.audit_log[0]
    assert isinstance(entry, ConnectorAuditEntry)
    assert entry.provider == "openrouter"
    assert entry.method == "POST"
    assert entry.status_code == 200
    assert entry.auth_headers_sent is False
    assert entry.latency_ms >= 0.0


def test_llm_ollama_url_and_zero_auth_headers() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        _assert_no_auth_headers(request)
        assert (
            str(request.url)
            == "https://api.sprites.dev/v1/gateway/ollama/conn_ol_77/v1/chat/completions"
        )
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "Storm brewing."}}]},
        )

    cfg = GatewayConfig(
        llm_provider="ollama",
        llm_connection_id="conn_ol_77",
        llm_model="qwen2.5:14b",
    )
    client = LLMConnectorClient(cfg, transport=httpx.MockTransport(handler))
    reply = client.complete("sys", "usr")

    assert reply == "Storm brewing."
    assert len(client.audit_log) == 1
    assert client.audit_log[0].provider == "ollama"
    assert client.audit_log[0].auth_headers_sent is False


def test_llm_mock_mode_returns_structured_weird_uncle_json() -> None:
    cfg = GatewayConfig(mock_mode=True)
    client = LLMConnectorClient(cfg)

    raw = client.complete("sys", "Chicago 1002 hPa")
    parsed = json.loads(raw)
    assert "briefing" in parsed
    assert isinstance(parsed["turkey_brine_index"], (int, str))
    assert "commute_survival_odds" in parsed
    assert "recommended_action" in parsed
    assert isinstance(parsed["checkpoint_recommended"], bool)
    assert len(client.audit_log) == 1
    assert client.audit_log[0].auth_headers_sent is False
    assert client.audit_log[0].status_code == 200


def test_llm_http_error_still_records_audit_entry() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        _assert_no_auth_headers(request)
        return httpx.Response(502, json={"error": "upstream gateway error"})

    cfg = GatewayConfig(llm_provider="openrouter", llm_connection_id="conn_err")
    client = LLMConnectorClient(cfg, transport=httpx.MockTransport(handler))

    with pytest.raises(httpx.HTTPStatusError):
        client.complete("sys", "usr")

    assert len(client.audit_log) == 1
    assert client.audit_log[0].status_code == 502
    assert client.audit_log[0].auth_headers_sent is False


def test_llm_validation_errors() -> None:
    with pytest.raises(ValueError, match="llm_connection_id"):
        LLMConnectorClient(GatewayConfig(llm_connection_id="")).complete("s", "u")

    with pytest.raises(ValueError, match="Unsupported llm_provider"):
        LLMConnectorClient(
            GatewayConfig(llm_provider="unknown", llm_connection_id="c1")
        ).complete("s", "u")


def test_github_get_recent_activity_repo_issues_and_zero_auth_headers() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        _assert_no_auth_headers(request)
        assert request.method == "GET"
        assert request.url.path == "/v1/gateway/github/gh_conn_1/repos/acme/weather/issues"
        assert request.url.params["per_page"] == "3"
        assert request.url.params["state"] == "all"
        return httpx.Response(
            200,
            json=[
                {"number": 1, "title": "Issue 1"},
                {"number": 2, "title": "Issue 2"},
                {"number": 3, "title": "Issue 3"},
            ],
        )

    cfg = GatewayConfig(github_connection_id="gh_conn_1", github_repo="acme/weather")
    client = GitHubConnectorClient(cfg, transport=httpx.MockTransport(handler))
    issues = client.get_recent_activity(limit=3)

    assert len(issues) == 3
    assert issues[0]["title"] == "Issue 1"
    assert len(client.audit_log) == 1
    assert client.audit_log[0].provider == "github"
    assert client.audit_log[0].auth_headers_sent is False


def test_github_get_recent_activity_user_repos_fallback() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        _assert_no_auth_headers(request)
        assert request.method == "GET"
        assert request.url.path == "/v1/gateway/github/gh_conn_2/user/repos"
        return httpx.Response(200, json=[{"name": "bunker-repo"}])

    cfg = GatewayConfig(github_connection_id="gh_conn_2", github_repo="")
    client = GitHubConnectorClient(cfg, transport=httpx.MockTransport(handler))
    repos = client.get_recent_activity(limit=5)

    assert repos == [{"name": "bunker-repo"}]
    assert client.audit_log[0].auth_headers_sent is False


def test_github_create_advisory_issue_and_zero_auth_headers() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        _assert_no_auth_headers(request)
        assert request.method == "POST"
        assert (
            str(request.url)
            == "https://api.sprites.dev/v1/gateway/github/gh_conn_3/repos/acme/bunker/issues"
        )
        body = json.loads(request.content.decode("utf-8"))
        assert body == {
            "title": "Severe Barometric Drop",
            "body": "Batten down the hatches.",
            "labels": ["barometric-uncle", "severe"],
        }
        return httpx.Response(
            201,
            json={
                "number": 99,
                "title": body["title"],
                "html_url": "https://github.com/acme/bunker/issues/99",
            },
        )

    cfg = GatewayConfig(github_connection_id="gh_conn_3", github_repo="acme/bunker")
    client = GitHubConnectorClient(cfg, transport=httpx.MockTransport(handler))
    created = client.create_advisory_issue(
        title="Severe Barometric Drop",
        body="Batten down the hatches.",
        labels=["barometric-uncle", "severe"],
    )

    assert created["number"] == 99
    assert created["html_url"] == "https://github.com/acme/bunker/issues/99"
    assert len(client.audit_log) == 1
    assert client.audit_log[0].method == "POST"
    assert client.audit_log[0].status_code == 201
    assert client.audit_log[0].auth_headers_sent is False


def test_github_mock_mode_and_validation() -> None:
    mock_cfg = GatewayConfig(mock_mode=True, github_repo="acme/bunker")
    mock_client = GitHubConnectorClient(mock_cfg)
    activity = mock_client.get_recent_activity(limit=2)
    assert len(activity) == 1
    assert activity[0]["mock"] is True

    issue = mock_client.create_advisory_issue("Title", "Body", labels=["alert"])
    assert issue["mock"] is True
    assert issue["title"] == "Title"
    assert len(mock_client.audit_log) == 2
    assert all(not entry.auth_headers_sent for entry in mock_client.audit_log)

    with pytest.raises(ValueError, match="github_connection_id"):
        GitHubConnectorClient(GatewayConfig(github_connection_id="")).get_recent_activity()

    with pytest.raises(ValueError, match="github_repo"):
        GitHubConnectorClient(
            GatewayConfig(github_connection_id="gh_1", github_repo="")
        ).create_advisory_issue("t", "b")


def test_gateway_config_barometric_env_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in (
        "SPRITES_GATEWAY_BASE",
        "SPRITES_LLM_PROVIDER",
        "SPRITES_LLM_CONNECTION_ID",
        "SPRITES_LLM_MODEL",
        "SPRITES_GITHUB_CONNECTION_ID",
        "SPRITES_GITHUB_REPO",
        "SPRITES_MOCK_MODE",
    ):
        monkeypatch.delenv(var, raising=False)

    monkeypatch.setenv("BAROMETRIC_LLM_PROVIDER", "openrouter")
    monkeypatch.setenv("BAROMETRIC_LLM_CONNECTION_ID", "conn_baro_1")
    monkeypatch.setenv("BAROMETRIC_GITHUB_CONNECTION_ID", "conn_gh_baro")
    monkeypatch.setenv("BAROMETRIC_GITHUB_REPO", "uncle/bunker")
    monkeypatch.setenv("BAROMETRIC_MOCK_MODE", "true")

    cfg = GatewayConfig.from_env()
    assert cfg.llm_provider == "openrouter"
    assert cfg.llm_connection_id == "conn_baro_1"
    assert cfg.github_connection_id == "conn_gh_baro"
    assert cfg.github_repo == "uncle/bunker"
    assert cfg.mock_mode is True


def test_llm_mock_mode_conversational_question_response() -> None:
    cfg = GatewayConfig(mock_mode=True)
    client = LLMConnectorClient(cfg)
    raw = client.complete("CONVERSATIONAL", "Telemetry...\nQUESTION: Can I deep-fry a turkey?")
    parsed = json.loads(raw)
    assert "answer" in parsed
    assert "verdict" in parsed
    assert isinstance(parsed["checkpoint_recommended"], bool)
    assert client.audit_log[0].auth_headers_sent is False


def test_synthesize_local_response_distinct_dynamic_answers() -> None:
    """Verify synthesize_local_response produces distinct data-grounded answers without static boilerplate."""
    cfg = GatewayConfig(llm_provider="openrouter", llm_connection_id="", mock_mode=False)
    client = LLMConnectorClient(cfg)

    tokyo_prompt = (
        "Location Telemetry:\n"
        "- Tokyo [query_target]: temp=16.5C, wind=7.2m/s, msl=1014.0hPa, 6h_delta=+0.5hPa, elev=40.0m, boil=100.2C, risk=18.0/100 (LOW)\n"
        "Synoptic Kinematics:\n"
        "- Tokyo: vorticity=2.4, rossby=34.0\n"
        "QUESTION: What is the weather in Tokyo?"
    )
    compare_prompt = (
        "Location Telemetry:\n"
        "- Miami [query_target]: temp=27.8C, wind=11.4m/s, msl=1006.5hPa, 6h_delta=-2.8hPa, elev=2.0m, boil=99.8C, risk=54.0/100 (ELEVATED)\n"
        "- Denver [query_target]: temp=6.1C, wind=14.8m/s, msl=1019.2hPa, 6h_delta=+1.2hPa, elev=1609.0m, boil=94.6C, risk=48.0/100 (ELEVATED)\n"
        "Synoptic Kinematics:\n"
        "- Miami: vorticity=6.8, rossby=62.5\n"
        "QUESTION: Compare storm risk in Miami vs Denver"
    )

    raw_tokyo = client.synthesize_local_response("CONVERSATIONAL", tokyo_prompt)
    raw_compare = client.synthesize_local_response("CONVERSATIONAL", compare_prompt)

    parsed_tokyo = json.loads(raw_tokyo)
    parsed_compare = json.loads(raw_compare)

    assert parsed_tokyo["answer"]
    assert parsed_compare["answer"]
    assert parsed_tokyo["answer"] != parsed_compare["answer"]
    assert "Earth2Sprite Planetary Research Co-Pilot analysis for" not in parsed_tokyo["answer"]
    assert "Earth2Sprite Planetary Research Co-Pilot analysis for" not in parsed_compare["answer"]
    assert "Tokyo" in parsed_tokyo["answer"]
    assert "Miami" in parsed_compare["answer"]
    assert "Denver" in parsed_compare["answer"]

    assert len(client.audit_log) == 2
    assert all(entry.provider == "openrouter:local-copilot" for entry in client.audit_log)
    assert all(entry.status_code == 200 for entry in client.audit_log)
    assert all(entry.auth_headers_sent is False for entry in client.audit_log)


def test_synthesize_local_response_natural_vs_scientific_styles() -> None:
    """Verify natural style produces conversational ChatGPT-like advice and scientific produces thermodynamics."""
    cfg = GatewayConfig(llm_provider="openrouter", llm_connection_id="", mock_mode=False)
    client = LLMConnectorClient(cfg)

    denver_prompt = (
        "Location Telemetry:\n"
        "- Denver Front Range [query_target]: temp=6.7C, feels_like=4.8C, wind=2.7m/s, msl=1025.2hPa, "
        "6h_delta=+0.7hPa, elev=1609.0m, sfc_p=842.4hPa, boil=94.9C, fryer=SAFE, risk=0.0/100 (LOW)\n"
        "Synoptic Kinematics:\n"
        "- Denver Front Range: elev=1609m, grad=1.12, adv=+0.15, vorticity=+0.42, rossby=24.5, cavitation=36.7\n"
        "QUESTION: Is it safe to deep fry a turkey outside today in Denver?"
    )

    raw_natural = client.synthesize_local_response("CONVERSATIONAL", denver_prompt, style="natural")
    parsed_natural = json.loads(raw_natural)
    ans_lower = parsed_natural["answer"].lower()
    assert "safe" in ans_lower
    assert "deep-fry" in ans_lower or "deep fry" in ans_lower
    assert "elevation" in ans_lower or "boil" in ans_lower or "altitude" in ans_lower
    assert "safe" in parsed_natural["verdict"].lower()

    raw_sci = client.synthesize_local_response("CONVERSATIONAL", denver_prompt, style="scientific")
    parsed_sci = json.loads(raw_sci)
    assert "hypsometric" in parsed_sci["answer"].lower()
    assert "antoine" in parsed_sci["answer"].lower()
    assert "thermodynamic" in parsed_sci["verdict"].lower()
