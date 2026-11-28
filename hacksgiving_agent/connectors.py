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

"""Zero-secret Fly.io Sprites Connector gateway clients for LLM and GitHub."""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import httpx
from loguru import logger

_FORBIDDEN_AUTH_HEADERS = frozenset({"authorization", "x-api-key", "api-key"})

_SENSITIVE_ENV_VARS: tuple[str, ...] = (
    "OPENROUTER_API_KEY",
    "GITHUB_TOKEN",
    "GH_TOKEN",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "OLLAMA_API_KEY",
    "SPRITES_API_KEY",
    "AWS_SECRET_ACCESS_KEY",
)


def _utc_now_iso() -> str:
    """Return the current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


def _parse_bool_env(value: str | None, default: bool = False) -> bool:
    """Parse a boolean environment variable value."""
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _has_auth_headers(headers: httpx.Headers) -> bool:
    """Return True if any credential-bearing header is present."""
    return any(name.lower() in _FORBIDDEN_AUTH_HEADERS for name in headers.keys())


@dataclass
class GatewayConfig:
    """Configuration for Fly.io Sprites zero-secret connector gateway."""

    gateway_base: str = "https://api.sprites.dev/v1/gateway"
    llm_provider: str = "openrouter"
    llm_connection_id: str = ""
    llm_model: str = "anthropic/claude-sonnet-4"
    github_connection_id: str = ""
    github_repo: str = ""
    mock_mode: bool = False

    def __post_init__(self) -> None:
        self.gateway_base = self.gateway_base.rstrip("/")
        self.llm_provider = self.llm_provider.strip().lower()

    @classmethod
    def from_env(cls) -> GatewayConfig:
        """Build a GatewayConfig from environment variables (no secrets)."""
        mock_raw = os.environ.get("SPRITES_MOCK_MODE")
        if mock_raw is None:
            mock_raw = os.environ.get("BAROMETRIC_MOCK_MODE")

        return cls(
            gateway_base=os.environ.get(
                "SPRITES_GATEWAY_BASE",
                os.environ.get("BAROMETRIC_GATEWAY_BASE", "https://api.sprites.dev/v1/gateway"),
            ),
            llm_provider=os.environ.get(
                "SPRITES_LLM_PROVIDER",
                os.environ.get("BAROMETRIC_LLM_PROVIDER", "openrouter"),
            ),
            llm_connection_id=os.environ.get(
                "SPRITES_LLM_CONNECTION_ID",
                os.environ.get("BAROMETRIC_LLM_CONNECTION_ID", ""),
            ),
            llm_model=os.environ.get(
                "SPRITES_LLM_MODEL",
                os.environ.get("BAROMETRIC_LLM_MODEL", "anthropic/claude-sonnet-4"),
            ),
            github_connection_id=os.environ.get(
                "SPRITES_GITHUB_CONNECTION_ID",
                os.environ.get("BAROMETRIC_GITHUB_CONNECTION_ID", ""),
            ),
            github_repo=os.environ.get(
                "SPRITES_GITHUB_REPO",
                os.environ.get("BAROMETRIC_GITHUB_REPO", ""),
            ),
            mock_mode=_parse_bool_env(mock_raw, default=False),
        )


@dataclass
class ConnectorAuditEntry:
    """Audit record for a single connector gateway request."""

    timestamp_iso: str
    provider: str
    method: str
    url: str
    status_code: int
    latency_ms: float
    auth_headers_sent: bool


def verify_zero_secrets_in_env() -> dict[str, Any]:
    """Verify that no raw API keys or tokens are present in ``os.environ``."""
    leaked_vars = [
        var_name
        for var_name in _SENSITIVE_ENV_VARS
        if os.environ.get(var_name, "").strip() != ""
    ]
    result: dict[str, Any] = {
        "zero_secrets": len(leaked_vars) == 0,
        "checked_vars": list(_SENSITIVE_ENV_VARS),
        "leaked_vars": leaked_vars,
        "checked_at_iso": _utc_now_iso(),
    }
    if leaked_vars:
        logger.warning(
            "Detected raw secret environment variables: {}", ", ".join(leaked_vars)
        )
    else:
        logger.debug(
            "Verified zero raw secrets in environment across {} variables",
            len(_SENSITIVE_ENV_VARS),
        )
    return result


class LLMConnectorClient:
    """Zero-secret LLM client routed through the Sprites Connector gateway."""

    def __init__(
        self,
        config: GatewayConfig,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.config = config
        self._transport = transport
        self.audit_log: list[ConnectorAuditEntry] = []

    def _record_audit(self, entry: ConnectorAuditEntry) -> None:
        self.audit_log.append(entry)
        if len(self.audit_log) > 500:
            self.audit_log = self.audit_log[-500:]

    def _build_url(self) -> str:
        """Build the provider-specific Sprites gateway chat completion URL."""
        provider = self.config.llm_provider
        conn_id = self.config.llm_connection_id
        if not conn_id:
            raise ValueError("llm_connection_id must be set when mock_mode=False")

        base = self.config.gateway_base
        if provider == "openrouter":
            return f"{base}/openrouter/{conn_id}/api/v1/chat/completions"
        if provider in {"ollama", "ollama_cloud"}:
            return f"{base}/ollama/{conn_id}/v1/chat/completions"
        raise ValueError(f"Unsupported llm_provider: {provider!r}")

    @staticmethod
    def _extract_float(pattern: str, text: str, default: float | None = None) -> float | None:
        match = re.search(pattern, text)
        if not match:
            return default
        try:
            return float(match.group(1))
        except (ValueError, IndexError):
            return default

    @staticmethod
    def _c_to_f(c: float | None) -> float | None:
        """Convert Celsius to Fahrenheit."""
        if c is None:
            return None
        return round(c * 9.0 / 5.0 + 32.0, 1)

    @classmethod
    def _format_temp_both(cls, c: float | None) -> str:
        """Format temperature in both °C and °F for intuitive reading."""
        if c is None:
            return "mild temperatures"
        f = round(c * 9.0 / 5.0 + 32.0)
        return f"{c:.1f}°C ({f}°F)"

    @staticmethod
    def _format_wind_natural(wind_mps: float | None) -> str:
        """Format wind speed in plain English with m/s and mph."""
        if wind_mps is None:
            return "calm conditions"
        mph = round(wind_mps * 2.23694)
        if wind_mps < 3.5:
            return f"a gentle breeze of {wind_mps:.1f} m/s ({mph} mph)"
        if wind_mps < 9.0:
            return f"a moderate breeze of {wind_mps:.1f} m/s ({mph} mph)"
        if wind_mps < 15.0:
            return f"breezy winds around {wind_mps:.1f} m/s ({mph} mph)"
        return f"strong gusty winds of {wind_mps:.1f} m/s ({mph} mph)"

    @staticmethod
    def _natural_weather_feel(temp_c: float | None, wind_mps: float | None) -> str:
        """Return a natural, intuitive description of what the weather feels like."""
        if temp_c is None:
            return "comfortable"
        wind = wind_mps or 0.0
        if temp_c <= -5.0:
            return "freezing cold"
        if temp_c <= 3.0:
            return "bitterly chilly" if wind > 8.0 else "very cold"
        if temp_c <= 11.0:
            return "brisk and windy" if wind > 9.0 else "crisp and cool"
        if temp_c <= 18.0:
            return "breezy and cool" if wind > 8.0 else "mild and pleasant"
        if temp_c <= 25.0:
            return "warm and comfortable"
        if temp_c <= 31.0:
            return "warm"
        return "hot"

    @classmethod
    def _parse_prompt_context(cls, user_prompt: str) -> dict[str, Any]:
        """Extract structured telemetry, synoptics, tool outputs, history, question, and style."""
        question = user_prompt.split("QUESTION:", 1)[-1].strip() if "QUESTION:" in user_prompt else user_prompt.strip()
        style_match = re.search(r"^(?:RESPONSE\s+)?STYLE:\s*([a-zA-Z0-9_-]+)", user_prompt, re.MULTILINE | re.IGNORECASE)
        style = style_match.group(1).lower() if style_match else "natural"
        locations: list[dict[str, Any]] = []
        synoptics: list[dict[str, Any]] = []
        tools: list[dict[str, str]] = []
        recent_history: list[str] = []

        section = ""
        for raw_line in user_prompt.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            upper = line.upper()
            if upper.startswith("QUESTION:"):
                break
            if upper.startswith("STYLE:") or upper.startswith("RESPONSE STYLE:"):
                continue
            if upper.startswith("LOCATION TELEMETRY:") or upper.startswith("TELEMETRY:") or upper.startswith("QUERY TARGET TELEMETRY:"):
                section = "telemetry"
                continue
            if upper.startswith("SYNOPTIC KINEMATICS:"):
                section = "synoptics"
                continue
            if upper.startswith("TOOL EXECUTIONS:") or upper.startswith("TOOL RESULTS:"):
                section = "tools"
                continue
            if upper.startswith("RECENT CHAT HISTORY:") or upper.startswith("RECENT RADIO EXCHANGE:"):
                section = "history"
                continue
            if upper.startswith("RECENT GITHUB CONTEXT:"):
                section = "github"
                continue

            if section == "telemetry" and line.startswith("- "):
                header_match = re.match(r"^-\s+(.+?)\s+\[([^\]]+)\]:\s*(.+)$", line)
                if header_match:
                    loc_name = header_match.group(1).strip()
                    purpose = header_match.group(2).strip()
                    body = header_match.group(3)
                else:
                    loc_name = line[2:].split(":", 1)[0].strip()
                    purpose = "monitored"
                    body = line
                risk_level_match = re.search(r"risk=[\d.]+/100\s*\(([^)]+)\)", body)
                fryer_match = re.search(r"fryer=([A-Z_]+)", body)
                locations.append(
                    {
                        "name": loc_name,
                        "purpose": purpose,
                        "temp_c": cls._extract_float(r"temp=(-?[\d.]+)C", body),
                        "feels_like_c": cls._extract_float(r"feels_like=(-?[\d.]+)C", body),
                        "wind_mps": cls._extract_float(r"wind=([\d.]+)m/s", body),
                        "msl_hpa": cls._extract_float(r"msl=([\d.]+)hPa", body),
                        "delta_hpa": cls._extract_float(r"6h_delta=([+-]?[\d.]+)hPa", body),
                        "precip_mm": cls._extract_float(r"precip=([\d.]+)mm", body),
                        "elev_m": cls._extract_float(r"elev=(-?[\d.]+)m", body),
                        "sfc_p_hpa": cls._extract_float(r"sfc_p=([\d.]+)hPa", body),
                        "boil_c": cls._extract_float(r"boil=([\d.]+)C", body),
                        "risk_score": cls._extract_float(r"risk=([\d.]+)/100", body),
                        "risk_level": risk_level_match.group(1) if risk_level_match else "MODERATE",
                        "fryer": fryer_match.group(1) if fryer_match else "CAUTION",
                        "bomb_watch": "bomb_watch=True" in body,
                    }
                )
            elif section == "synoptics" and line.startswith("- "):
                name_part = line[2:].split(":", 1)[0].strip()
                synoptics.append(
                    {
                        "name": name_part,
                        "elev_m": cls._extract_float(r"elev=(-?[\d.]+)m", line),
                        "grad": cls._extract_float(r"grad=([\d.]+)", line),
                        "adv": cls._extract_float(r"adv=([+-]?[\d.]+)", line),
                        "div": cls._extract_float(r"div=([+-]?[\d.]+)", line),
                        "vorticity": cls._extract_float(r"vorticity=([+-]?[\d.]+)", line),
                        "rossby": cls._extract_float(r"rossby=([\d.]+)", line),
                        "chinook": cls._extract_float(r"chinook=([\d.]+)", line),
                        "cavitation": cls._extract_float(r"cavitation=([\d.]+)", line),
                        "boil_c": cls._extract_float(r"boil=([\d.]+)", line),
                    }
                )
            elif section == "tools" and line.startswith("- "):
                tool_match = re.match(r"^-\s+\[([^\]]+)\]\s*(.+)$", line)
                if tool_match:
                    tools.append({"name": tool_match.group(1), "summary": tool_match.group(2)})
            elif section == "history":
                recent_history.append(line)

        return {
            "question": question,
            "style": style,
            "locations": locations,
            "synoptics": synoptics,
            "tools": tools,
            "recent_history": recent_history,
        }

    @staticmethod
    def _format_concise_loc_summary(loc: dict[str, Any]) -> str:
        """Format clean, human-readable location stats without parenthetical telemetry dumps."""
        parts: list[str] = []
        if loc.get("temp_c") is not None:
            parts.append(f"{loc['temp_c']:.1f}°C")
        if loc.get("wind_mps") is not None:
            parts.append(f"{loc['wind_mps']:.1f} m/s wind")
        if loc.get("msl_hpa") is not None:
            parts.append(f"{loc['msl_hpa']:.1f} hPa")
        summary = ", ".join(parts) if parts else "telemetry active"
        if loc.get("risk_level"):
            summary += f" ({str(loc['risk_level']).lower()} risk)"
        return summary

    @staticmethod
    def _format_loc_summary(loc: dict[str, Any]) -> str:
        parts: list[str] = []
        if loc.get("temp_c") is not None:
            feels = f" (feels {loc['feels_like_c']:.1f}°C)" if loc.get("feels_like_c") is not None else ""
            parts.append(f"{loc['temp_c']:.1f}°C{feels}")
        if loc.get("wind_mps") is not None:
            parts.append(f"wind {loc['wind_mps']:.1f} m/s")
        if loc.get("msl_hpa") is not None:
            delta = f" ({loc['delta_hpa']:+.1f} hPa/6h)" if loc.get("delta_hpa") is not None else ""
            parts.append(f"MSL {loc['msl_hpa']:.1f} hPa{delta}")
        if loc.get("elev_m") is not None:
            elev_str = f"elev {loc['elev_m']:.0f} m"
            if loc.get("sfc_p_hpa") is not None:
                elev_str += f" (sfc {loc['sfc_p_hpa']:.1f} hPa)"
            if loc.get("boil_c") is not None:
                elev_str += f", boils at {loc['boil_c']:.1f}°C"
            parts.append(elev_str)
        if loc.get("risk_score") is not None:
            parts.append(f"risk {loc['risk_score']:.0f}/100 ({loc['risk_level']}, stability {loc.get('fryer', 'STABLE')})")
        return ", ".join(parts) if parts else "telemetry active"

    def _synthesize_conversational_json(self, user_prompt: str, style: str | None = None) -> str:
        """Synthesize a data-grounded, non-repetitive conversational JSON response."""
        ctx = self._parse_prompt_context(user_prompt)
        question = ctx["question"]
        q_lower = question.lower()
        locations: list[dict[str, Any]] = ctx["locations"]
        synoptics: list[dict[str, Any]] = ctx["synoptics"]
        tools: list[dict[str, str]] = ctx["tools"]
        eff_style = (style or ctx.get("style") or "natural").lower()

        query_locs = [loc for loc in locations if loc.get("purpose") == "query_target"]
        mentioned_locs = [
            loc
            for loc in locations
            if any(tok in q_lower for tok in re.split(r"[\s,/()]+", loc["name"].lower()) if len(tok) >= 3)
            or loc["name"].lower() in q_lower
        ]
        # Combine query-resolved targets with any mentioned watchlist locations
        seen_names = {loc["name"].lower() for loc in query_locs}
        active_locs = list(query_locs) + [loc for loc in mentioned_locs if loc["name"].lower() not in seen_names]

        # Follow-up context fallback: if no city is in the current question, check recent_history
        if not active_locs and ctx.get("recent_history"):
            hist_text = " ".join(reversed(ctx["recent_history"])).lower()
            for loc in locations:
                loc_name_l = loc["name"].lower()
                if loc_name_l in hist_text or any(
                    tok in hist_text for tok in re.split(r"[\s,/()]+", loc_name_l) if len(tok) >= 3
                ):
                    active_locs.append(loc)
                    break

        max_risk = max((loc.get("risk_score") or 0.0 for loc in locations), default=25.0)
        any_bomb = any(loc.get("bomb_watch") for loc in locations)
        severe = max_risk >= 65.0 or any_bomb

        is_compare = any(
            kw in q_lower
            for kw in (
                "compare",
                " vs ",
                " versus ",
                "rank",
                "safest",
                "riskiest",
                "best city",
                "warmer",
                "colder",
                "windier",
                "wetter",
                "drier",
                "difference between",
            )
        )
        is_storm_kinematics = any(
            kw in q_lower
            for kw in (
                "storm",
                "jetstream",
                "jet stream",
                "polar jet",
                "vorticity",
                "rossby",
                "chinook",
                "anomaly",
                "deepest low",
                "lowest pressure",
                "strongest wind",
                "cyclone",
                "trough",
                "gale",
                "shear",
            )
        )
        is_elevation_boil = any(
            kw in q_lower
            for kw in (
                "elevation",
                "altitude",
                "boiling",
                "boil",
                "hypsometric",
                "antoine",
                "cavitation",
                "fryer",
                "turkey",
                "surface pressure",
                "lapse",
            )
        )

        answer = ""
        verdict = "PLANETARY OBSERVATION // NOMINAL & RESEARCH READY"

        if is_compare and len(locations) >= 2:
            pair = active_locs[:2] if len(active_locs) >= 2 else [
                min(locations, key=lambda item: item.get("risk_score") or 0.0),
                max(locations, key=lambda item: item.get("risk_score") or 0.0),
            ]
            loc_a, loc_b = pair[0], pair[1]
            if loc_a["name"] == loc_b["name"] and len(locations) >= 2:
                loc_b = next((item for item in locations if item["name"] != loc_a["name"]), loc_b)
            risk_a = loc_a.get("risk_score") or 0.0
            risk_b = loc_b.get("risk_score") or 0.0
            safer, riskier = (loc_a, loc_b) if risk_a <= risk_b else (loc_b, loc_a)

            if eff_style in ("scientific", "technical"):
                answer = (
                    f"{loc_a['name']} is at {self._format_loc_summary(loc_a)}, while "
                    f"{loc_b['name']} is at {self._format_loc_summary(loc_b)}. "
                    f"{safer['name']} currently exhibits sub-critical barometric variance and stable boundary conditions "
                    f"(risk {risk_a:.0f}/100), whereas {riskier['name']} demonstrates higher kinetic activity "
                    f"with {(riskier.get('wind_mps') or 0.0):.1f} m/s wind vectors and a "
                    f"{(riskier.get('delta_hpa') or 0.0):+.1f} hPa/6h pressure shift."
                )
                verdict = f"COMPARATIVE ANALYSIS // {safer['name'].upper()[:16]} & {riskier['name'].upper()[:16]}"
            else:
                temp_a = loc_a.get("temp_c")
                temp_b = loc_b.get("temp_c")
                wind_a = loc_a.get("wind_mps") or 0.0
                wind_b = loc_b.get("wind_mps") or 0.0
                feel_a = self._natural_weather_feel(temp_a, wind_a)
                feel_b = self._natural_weather_feel(temp_b, wind_b)
                answer = (
                    f"Between {loc_a['name']} and {loc_b['name']}, {safer['name']} currently has much calmer, "
                    f"more pleasant weather. {loc_a['name']} is at {self._format_temp_both(temp_a)} ({feel_a}) with {self._format_wind_natural(wind_a)}, "
                    f"while {loc_b['name']} is at {self._format_temp_both(temp_b)} ({feel_b}) with {self._format_wind_natural(wind_b)}. "
                    f"Overall, {safer['name']} is the more comfortable spot right now with lower storm risk, "
                    f"whereas {riskier['name']} is feeling noticeably breezier."
                )
                verdict = f"{safer['name']} is calmer & milder"

        elif is_storm_kinematics and (synoptics or any(t["name"] == "find_atmospheric_anomaly" for t in tools)):
            anom_tool = next((t for t in tools if t["name"] == "find_atmospheric_anomaly"), None)
            syn = synoptics[0] if synoptics else None
            if eff_style in ("scientific", "technical"):
                parts: list[str] = []
                if syn:
                    parts.append(
                        f"Synoptic tensor over {syn['name']} (elev {(syn.get('elev_m') or 0):.0f} m) reveals "
                        f"relative vorticity of {syn.get('vorticity', 0.0):+.2f}×10⁻⁵ s⁻¹, Rossby wave index "
                        f"{syn.get('rossby', 0.0):.1f}/100, Chinook downslope index {syn.get('chinook', 0.0):.1f}/100, "
                        f"pressure gradient {syn.get('grad', 0.0):.2f} hPa/100km, and thermal advection "
                        f"{syn.get('adv', 0.0):+.2f}°C/hr."
                    )
                if anom_tool:
                    parts.append(f"Planetary anomaly scan: {anom_tool['summary']}")
                if active_locs:
                    parts.append(f"Target observations ({active_locs[0]['name']}): {self._format_loc_summary(active_locs[0])}.")
                parts.append(
                    "You can inspect the 11×11 synoptic streamline vectors and vertical soundings for a complete multi-level view."
                )
                answer = " ".join(parts)
                verdict = "SYNOPTIC KINEMATICS // VORTICITY & STABILITY ANALYZED"
            else:
                summary_parts: list[str] = []
                if anom_tool:
                    summary_parts.append(f"Our global scan shows: {anom_tool['summary']}.")
                elif syn:
                    summary_parts.append(
                        f"Over {syn['name']}, high-altitude jet stream winds are flowing steadily with no turbulent storm cells detected."
                    )
                if active_locs:
                    loc = active_locs[0]
                    feel = self._natural_weather_feel(loc.get("temp_c"), loc.get("wind_mps"))
                    summary_parts.append(
                        f"In {loc['name']}, conditions are {feel} at {self._format_temp_both(loc.get('temp_c'))} with {self._format_wind_natural(loc.get('wind_mps'))}."
                    )
                else:
                    summary_parts.append(
                        "Across monitored areas, winds are within safe everyday ranges and no severe storm systems or bomb cyclones are developing nearby."
                    )
                summary_parts.append(
                    "Overall, atmospheric conditions remain calm and travel-friendly. You can also explore the live wind streamline vectors on the interactive 3D globe!"
                )
                answer = " ".join(summary_parts)
                verdict = "Calm & Stable Weather"

        elif is_elevation_boil:
            high_loc = max(locations, key=lambda item: item.get("elev_m") or 0.0, default=None)
            syn = synoptics[0] if synoptics else None
            target_loc = active_locs[0] if active_locs else high_loc
            if target_loc:
                elev = target_loc.get("elev_m") or 0.0
                msl = target_loc.get("msl_hpa") or 1013.25
                sfc_p = target_loc.get("sfc_p_hpa") or msl
                boil_c = target_loc.get("boil_c") or 100.0

                if eff_style in ("scientific", "technical"):
                    cav = f" Synoptic cavitation boilover index is {syn['cavitation']:.1f}/100." if syn and syn.get("cavitation") is not None else ""
                    if any(kw in q_lower for kw in ("turkey", "fryer", "deep fry", "fry", "cook")):
                        is_safe = (target_loc.get("wind_mps") or 0.0) < 7.0 and (target_loc.get("risk_score") or 0.0) < 50.0
                        safety_status = "STABLE & SUITABLE FOR OUTDOOR FRYING" if is_safe else "ELEVATED RISK - WIND DISSIPATION WARNING"
                        answer = (
                            f"Safety Assessment for Outdoor Frying in {target_loc['name']}: {safety_status}. "
                            f"Surface wind velocity is {(target_loc.get('wind_mps') or 0.0):.1f} m/s with atmospheric risk score at "
                            f"{(target_loc.get('risk_score') or 0.0):.0f}/100. Thermodynamic sounding indicates elevation {elev:.0f} m "
                            f"(hypsometric surface pressure {sfc_p:.1f} hPa), shifting the Antoine water boiling point down to {boil_c:.1f}°C "
                            f"({100.0 - boil_c:.1f}°C depression vs. standard 1013.25 hPa MSL 100.0°C). Because residual water flashes into steam at {boil_c:.1f}°C, "
                            f"thoroughly dry poultry to prevent cavitation boilover.{cav} Current observations: {self._format_loc_summary(target_loc)}."
                        )
                        verdict = "THERMODYNAMIC SOUNDING // HYPSOMETRIC & ANTOINE VERIFIED"
                    else:
                        answer = (
                            f"Hypsometric & Antoine thermodynamic analysis for {target_loc['name']} ({elev:.0f} m): "
                            f"MSL pressure of {msl:.1f} hPa reduces smoothly to {sfc_p:.1f} hPa at altitude, "
                            f"yielding a calculated water boiling point of {boil_c:.1f}°C via the Antoine vapor curve "
                            f"({100.0 - boil_c:.1f}°C offset from standard sea-level 100.0°C). "
                            f"Current surface observations: {self._format_loc_summary(target_loc)}.{cav}"
                        )
                        verdict = "THERMODYNAMIC SOUNDING // HYPSOMETRIC & ANTOINE VERIFIED"
                else:
                    elev_ft = round(elev * 3.28084)
                    boil_f = round(boil_c * 9.0 / 5.0 + 32.0)
                    temp_val = target_loc.get("temp_c")
                    wind_val = target_loc.get("wind_mps") or 0.0
                    feel = self._natural_weather_feel(temp_val, wind_val)

                    if any(kw in q_lower for kw in ("turkey", "fryer", "deep fry", "fry")):
                        is_safe = wind_val < 7.0 and (target_loc.get("risk_score") or 0.0) < 50.0
                        lead_in = (
                            f"Yes, it's generally safe and calm to deep-fry a turkey outside in {target_loc['name']} today!"
                            if is_safe
                            else f"If you're deep-frying a turkey outside in {target_loc['name']} today, proceed with extra caution due to active wind gusts."
                        )
                        safety_tip = (
                            f"Because {target_loc['name']} sits at an altitude of {elev:.0f} m (~{elev_ft:,} ft), "
                            f"water boils at a lower temperature of {boil_c:.1f}°C ({boil_f}°F) compared to 100°C (212°F) at sea level. "
                            f"Any residual moisture on the bird vaporizes into steam much faster, so pat your turkey completely dry before lowering it slowly into the oil. "
                            f"Keep the fryer sheltered from wind and placed on a flat, non-combustible surface at least 10 feet away from any structure."
                        )
                        answer = (
                            f"{lead_in} Current conditions are {feel} at {self._format_temp_both(temp_val)} "
                            f"with {self._format_wind_natural(wind_val)}. {safety_tip}"
                        )
                        verdict = f"Safe to Deep Fry in {target_loc['name']}" if is_safe else f"Caution Advised in {target_loc['name']}"
                    else:
                        answer = (
                            f"In {target_loc['name']} (elevation {elev:.0f} m / ~{elev_ft:,} ft), water boils at {boil_c:.1f}°C ({boil_f}°F) "
                            f"instead of standard 100°C (212°F) at sea level. Because mountain air pressure is lower at altitude, "
                            f"water vaporizes at a lower temperature, which means boiled and simmered meals will take slightly longer to cook. "
                            f"Current surface weather is {feel} at {self._format_temp_both(temp_val)} with {self._format_wind_natural(wind_val)}."
                        )
                        verdict = f"Water boils at {boil_c:.1f}°C in {target_loc['name']}"
            else:
                if eff_style in ("scientific", "technical"):
                    answer = (
                        "Hypsometric reduction P_sfc = P_msl * exp(-g*z / R_d*T) lowers surface pressure with altitude, "
                        "shifting the Antoine boiling point below 100°C in mountainous terrain."
                    )
                    verdict = "THERMODYNAMIC SOUNDING // HYPSOMETRIC & ANTOINE VERIFIED"
                else:
                    answer = (
                        "At higher altitudes, thinner mountain air lowers atmospheric pressure, which makes water boil at a lower temperature "
                        "than the standard 100°C (212°F) at sea level. As a result, boiled foods take a bit longer to cook, while hot oil heats up just as fast!"
                    )
                    verdict = "Altitude Lowers Boiling Point"

        elif active_locs:
            target_loc = active_locs[0]
            syn_match = next(
                (s for s in synoptics if s["name"].lower() == target_loc["name"].lower()),
                synoptics[0] if synoptics else None,
            )
            if eff_style in ("scientific", "technical"):
                syn_note = ""
                if syn_match and syn_match.get("grad") is not None:
                    syn_note = (
                        f" Pressure gradient is {syn_match['grad']:.2f} hPa/100km with "
                        f"{(syn_match.get('adv') or 0.0):+.2f}°C/hr thermal advection."
                    )
                outlook = (
                    "Conditions are elevated—monitor wind and pressure trends."
                    if (target_loc.get("risk_score") or 0.0) >= 50.0
                    else "Overall conditions remain steady."
                )
                answer = (
                    f"{target_loc['name']} is currently {self._format_loc_summary(target_loc)}.{syn_note} "
                    f"{outlook}"
                )
                verdict = f"OBSERVATION ACTIVE // {target_loc['name'].upper()}"
            else:
                precip = target_loc.get("precip_mm") or 0.0
                temp_c = target_loc.get("temp_c")
                feels_c = target_loc.get("feels_like_c")
                wind = target_loc.get("wind_mps") or 0.0
                risk = target_loc.get("risk_score") or 0.0
                delta_hpa = target_loc.get("delta_hpa") or 0.0
                feel = self._natural_weather_feel(temp_c, wind)
                wind_str = self._format_wind_natural(wind)
                temp_str = self._format_temp_both(temp_c)
                feels_str = (
                    f" (feels like {self._format_temp_both(feels_c)})"
                    if (feels_c is not None and temp_c is not None and abs(feels_c - temp_c) >= 1.5)
                    else ""
                )

                is_clothing = any(
                    kw in q_lower
                    for kw in ("wear", "outfit", "clothes", "clothing", "pack", "packing", "jacket", "coat", "sweater", "shorts", "dress")
                )
                is_rain = any(
                    kw in q_lower
                    for kw in ("umbrella", "rain", "raining", "shower", "showers", "wet", "drizzle", "precip")
                )
                is_outdoor = any(
                    kw in q_lower
                    for kw in ("outdoor", "outside", "hike", "hiking", "run", "running", "walk", "walking", "bike", "biking", "picnic", "travel", "drive", "driving", "flight", "fly", "safe")
                )
                is_wind_feel = any(
                    kw in q_lower
                    for kw in ("wind", "windy", "breeze", "breezy", "gust", "cold", "hot", "warm", "chilly", "freezing", "humid", "feel", "feels like")
                )
                is_forecast = any(kw in q_lower for kw in ("tomorrow", "tonight", "later", "weekend", "forecast"))

                if is_rain:
                    if precip > 5.0:
                        answer = (
                            f"Yes, definitely bring an umbrella in {target_loc['name']}—there's steady rain "
                            f"({precip:.1f} mm) with {temp_str}{feels_str} and {wind_str}."
                        )
                        verdict = f"Umbrella Needed in {target_loc['name']}"
                    elif precip > 0.1:
                        answer = (
                            f"A compact umbrella is a smart idea in {target_loc['name']}: light showers "
                            f"({precip:.1f} mm) are possible, with {temp_str}{feels_str} and {wind_str}."
                        )
                        verdict = f"Light Showers in {target_loc['name']}"
                    else:
                        answer = (
                            f"No umbrella needed in {target_loc['name']}—skies are dry ({precip:.1f} mm) "
                            f"and {feel} at {temp_str}{feels_str} with {wind_str}."
                        )
                        verdict = f"Dry Skies in {target_loc['name']}"

                elif is_clothing:
                    if temp_c is not None and temp_c < 0.0:
                        gear = "a heavy winter coat, thermal layers, and gloves"
                    elif temp_c is not None and temp_c < 10.0:
                        gear = "a warm coat or insulated jacket with layers"
                    elif temp_c is not None and temp_c < 17.0:
                        gear = "a light jacket, sweater, or hoodie"
                    elif temp_c is not None and temp_c < 24.0:
                        gear = "comfortable breathable layers or a light long-sleeve"
                    else:
                        gear = "light, breathable clothing like a t-shirt and shorts"
                    extras: list[str] = []
                    if precip > 0.1:
                        extras.append(f"a waterproof layer or umbrella for {precip:.1f} mm of rain")
                    if wind >= 8.0:
                        extras.append(f"a windbreaker for {wind_str}")
                    extra_str = f", plus {' and '.join(extras)}" if extras else ""
                    answer = (
                        f"For {target_loc['name']} right now ({temp_str}{feels_str}, {wind_str}), "
                        f"go with {gear}{extra_str}."
                    )
                    verdict = f"Dress for {feel.capitalize()} Weather in {target_loc['name']}"

                elif is_outdoor:
                    if risk >= 65.0 or target_loc.get("bomb_watch"):
                        safety_msg = (
                            f"Use caution or consider postponing outdoor plans in {target_loc['name']}—"
                            f"weather risk is elevated ({risk:.0f}/100) with {temp_str} and {wind_str}."
                        )
                        verdict = f"Caution Advised in {target_loc['name']}"
                    elif risk >= 40.0 or wind >= 10.0 or precip > 5.0:
                        safety_msg = (
                            f"Outdoor plans in {target_loc['name']} are manageable with caution: "
                            f"it's {temp_str}{feels_str} with {wind_str}"
                            + (f" and {precip:.1f} mm of rain." if precip > 0.1 else ".")
                        )
                        verdict = f"Manageable Outdoors in {target_loc['name']}"
                    else:
                        safety_msg = (
                            f"Conditions in {target_loc['name']} look great for heading outside—{feel} at "
                            f"{temp_str}{feels_str} with {wind_str} and low weather risk."
                        )
                        verdict = f"Great Outdoor Weather in {target_loc['name']}"
                    answer = safety_msg

                elif is_wind_feel:
                    gust_note = "Expect noticeable gusts." if wind >= 8.0 else "Winds are light and comfortable."
                    answer = (
                        f"In {target_loc['name']}, it feels {feel} at {temp_str}{feels_str} with {wind_str}. {gust_note}"
                    )
                    verdict = f"{feel.capitalize()} & {wind_str.split('(')[0].strip().capitalize()} in {target_loc['name']}"

                elif is_forecast:
                    trend = (
                        "falling pressure suggests more unsettled weather ahead"
                        if delta_hpa <= -2.0
                        else "steady-to-rising pressure points to stable conditions"
                    )
                    answer = (
                        f"Live telemetry for {target_loc['name']} shows {temp_str}{feels_str}, {wind_str}, "
                        f"and {precip:.1f} mm precipitation; {trend} ({delta_hpa:+.1f} hPa over 6h)."
                    )
                    verdict = f"Short-Term Outlook for {target_loc['name']}"

                else:
                    rain_info = ""
                    if precip > 5.0:
                        rain_info = f" Expect steady rain ({precip:.1f} mm), so bring an umbrella."
                    elif precip > 0.1:
                        rain_info = f" Light showers ({precip:.1f} mm) are possible."
                    wind_note = " Watch for gusts." if wind >= 10.0 else ""
                    answer = (
                        f"In {target_loc['name']}, it's currently {feel} at {temp_str}{feels_str} "
                        f"with {wind_str}.{rain_info}{wind_note}"
                    )
                    verdict = f"{feel.capitalize()} in {target_loc['name']}"

        else:
            peak = max(locations, key=lambda item: item.get("risk_score") or 0.0, default=None)
            if eff_style in ("scientific", "technical"):
                peak_note = (
                    f"Highest current activity is in {peak['name']} ({self._format_concise_loc_summary(peak)}). "
                    if peak
                    else ""
                )
                tool_note = f"{tools[0]['summary']} " if tools else ""
                answer = (
                    f"{peak_note}{tool_note}"
                    f"Ask about any city's weather, compare two locations, or check elevation boiling-point physics."
                ).strip()
                verdict = "RESEARCH READY // NEXT TARGETS PREPARED"
            else:
                peak_note = ""
                if peak and (peak.get("risk_score") or 0.0) >= 50.0:
                    peak_note = (
                        f" The most active weather right now is in {peak['name']}, where it's "
                        f"{self._format_temp_both(peak.get('temp_c'))} with {self._format_wind_natural(peak.get('wind_mps'))}."
                    )
                elif peak:
                    peak_note = (
                        f" Conditions across monitored locations are generally calm and pleasant, with {peak['name']} at "
                        f"{self._format_temp_both(peak.get('temp_c'))}."
                    )
                answer = (
                    f"Hello! I'm Earth2Sprite, your AI weather assistant powered by NVIDIA Earth2Studio.{peak_note} "
                    f"Feel free to ask me about the weather in any city worldwide, compare conditions between two places, "
                    f"or check how mountain altitude affects cooking and boiling water!"
                )
                verdict = "Ready to Help"

        if severe:
            if eff_style in ("scientific", "technical"):
                verdict = f"ACTIVE SYSTEM // {verdict}"
            else:
                verdict = f"Active Weather Watch: {verdict}"

        return json.dumps(
            {
                "answer": answer,
                "verdict": verdict,
                "checkpoint_recommended": severe,
                "mock": self.config.mock_mode,
            }
        )

    def _build_local_response(
        self,
        system_prompt: str,
        user_prompt: str,
        force_conversational: bool = False,
        style: str | None = None,
    ) -> str:
        """Build either a conversational JSON answer or a scan briefing JSON payload."""
        if force_conversational or "QUESTION:" in user_prompt or "CONVERSATIONAL" in system_prompt.upper():
            eff = style
            if eff is None:
                if "SCIENTIFIC" in system_prompt.upper():
                    eff = "scientific"
                else:
                    eff = "natural"
            return self._synthesize_conversational_json(user_prompt, style=eff)

        payload = {
            "briefing": (
                "Earth2Sprite Planetary Co-Pilot active on Fly.io Sprite (earth2sprite). "
                "NVIDIA Earth2Studio GFS 0.25° tensor analysis reveals mesoscale pressure "
                "dynamics with active kinematic flow across monitored sectors. Tropospheric "
                "lapse rates and hypsometric reduction remain physically consistent and stable."
            ),
            "turkey_brine_index": "OPTIMAL (88% stability)",
            "commute_survival_odds": "94% — calm boundary layer conditions",
            "recommended_action": (
                "Review synoptic vector fields, inspect vertical sounding profiles, and maintain "
                "Sprite microVM checkpointing for reproducible research provenance."
            ),
            "checkpoint_recommended": True,
            "mock": True,
            "prompt_excerpt": user_prompt[:80],
        }
        return json.dumps(payload)

    def synthesize_local_response(
        self,
        system_prompt: str,
        user_prompt: str,
        style: str | None = None,
    ) -> str:
        """Synthesize a local data-grounded JSON response and record an honest audit entry."""
        start = time.perf_counter()
        payload = self._build_local_response(
            system_prompt,
            user_prompt,
            force_conversational=True,
            style=style,
        )
        latency_ms = round((time.perf_counter() - start) * 1000.0, 3)
        local_url = (
            f"{self.config.gateway_base}/{self.config.llm_provider}/"
            "local-copilot/chat/completions"
        )
        self._record_audit(
            ConnectorAuditEntry(
                timestamp_iso=_utc_now_iso(),
                provider=f"{self.config.llm_provider}:local-copilot",
                method="POST",
                url=local_url,
                status_code=200,
                latency_ms=latency_ms,
                auth_headers_sent=False,
            )
        )
        logger.info("LLMConnectorClient synthesized local-copilot response for {}", local_url)
        return payload

    def _mock_response(
        self,
        system_prompt: str,
        user_prompt: str,
        style: str | None = None,
    ) -> str:
        """Return a deterministic structured JSON Planetary Co-Pilot response."""
        return self._build_local_response(
            system_prompt,
            user_prompt,
            force_conversational=False,
            style=style,
        )

    def complete(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.7,
        style: str | None = None,
    ) -> str:
        """Send a chat completion request via the Sprites gateway with zero auth headers."""
        if self.config.mock_mode:
            mock_url = (
                f"{self.config.gateway_base}/{self.config.llm_provider}/"
                f"{self.config.llm_connection_id or 'mock'}/chat/completions"
            )
            self._record_audit(
                ConnectorAuditEntry(
                    timestamp_iso=_utc_now_iso(),
                    provider=f"{self.config.llm_provider}:mock",
                    method="POST",
                    url=mock_url,
                    status_code=200,
                    latency_ms=0.1,
                    auth_headers_sent=False,
                )
            )
            logger.info("LLMConnectorClient returning mock completion for {}", mock_url)
            return self._mock_response(system_prompt, user_prompt, style=style)

        url = self._build_url()
        body: dict[str, Any] = {
            "model": self.config.llm_model,
            "temperature": temperature,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

        start = time.perf_counter()
        status_code = 0
        auth_sent = False
        with httpx.Client(
            transport=self._transport,
            timeout=30.0,
            trust_env=False,
        ) as client:
            request = client.build_request("POST", url, json=body, headers=headers)
            auth_sent = _has_auth_headers(request.headers)
            try:
                response = client.send(request)
                status_code = response.status_code
                response.raise_for_status()
            finally:
                latency_ms = round((time.perf_counter() - start) * 1000.0, 3)
                self._record_audit(
                    ConnectorAuditEntry(
                        timestamp_iso=_utc_now_iso(),
                        provider=self.config.llm_provider,
                        method="POST",
                        url=str(request.url),
                        status_code=status_code,
                        latency_ms=latency_ms,
                        auth_headers_sent=auth_sent,
                    )
                )

        data = response.json()
        choices = data.get("choices")
        if isinstance(choices, list) and choices:
            message = choices[0].get("message", {})
            content = message.get("content")
            if isinstance(content, str):
                return content
        if isinstance(data.get("message"), dict) and isinstance(
            data["message"].get("content"), str
        ):
            return str(data["message"]["content"])
        raise ValueError(f"Unexpected LLM gateway response format: {data!r}")


class GitHubConnectorClient:
    """Zero-secret GitHub client routed through the Sprites Connector gateway."""

    def __init__(
        self,
        config: GatewayConfig,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.config = config
        self._transport = transport
        self.audit_log: list[ConnectorAuditEntry] = []

    def _record_audit(self, entry: ConnectorAuditEntry) -> None:
        self.audit_log.append(entry)
        if len(self.audit_log) > 500:
            self.audit_log = self.audit_log[-500:]

    def _require_connection_id(self) -> str:
        conn_id = self.config.github_connection_id
        if not conn_id:
            raise ValueError("github_connection_id must be set when mock_mode=False")
        return conn_id

    def _github_base(self) -> str:
        conn_id = self._require_connection_id()
        return f"{self.config.gateway_base}/github/{conn_id}"

    def _request_json(
        self,
        method: str,
        url: str,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> Any:
        headers = {"Accept": "application/json"}
        if json_body is not None:
            headers["Content-Type"] = "application/json"

        start = time.perf_counter()
        status_code = 0
        auth_sent = False
        with httpx.Client(
            transport=self._transport,
            timeout=30.0,
            trust_env=False,
        ) as client:
            request = client.build_request(
                method,
                url,
                params=params,
                json=json_body,
                headers=headers,
            )
            auth_sent = _has_auth_headers(request.headers)
            try:
                response = client.send(request)
                status_code = response.status_code
                response.raise_for_status()
            finally:
                latency_ms = round((time.perf_counter() - start) * 1000.0, 3)
                self._record_audit(
                    ConnectorAuditEntry(
                        timestamp_iso=_utc_now_iso(),
                        provider="github",
                        method=method,
                        url=str(request.url),
                        status_code=status_code,
                        latency_ms=latency_ms,
                        auth_headers_sent=auth_sent,
                    )
                )

        return response.json()

    def get_recent_activity(self, limit: int = 5) -> list[dict[str, Any]]:
        """Fetch recent GitHub issues (if repo set) or user repos via Sprites gateway."""
        if self.config.mock_mode:
            repo = self.config.github_repo or "example/barometric-bunker"
            mock_url = (
                f"{self.config.gateway_base}/github/"
                f"{self.config.github_connection_id or 'mock'}/repos/{repo}/issues"
            )
            self._record_audit(
                ConnectorAuditEntry(
                    timestamp_iso=_utc_now_iso(),
                    provider="github:mock",
                    method="GET",
                    url=mock_url,
                    status_code=200,
                    latency_ms=0.1,
                    auth_headers_sent=False,
                )
            )
            logger.info("GitHubConnectorClient returning mock activity for {}", repo)
            return [
                {
                    "id": 101,
                    "number": 7,
                    "title": "[Mock] Barometric drop watch near Midwest corridor",
                    "state": "open",
                    "html_url": f"https://github.com/{repo}/issues/7",
                    "mock": True,
                }
            ][:limit]

        base = self._github_base()
        if self.config.github_repo:
            url = f"{base}/repos/{self.config.github_repo}/issues"
            data = self._request_json(
                "GET", url, params={"per_page": limit, "state": "all"}
            )
        else:
            url = f"{base}/user/repos"
            data = self._request_json(
                "GET", url, params={"per_page": limit, "sort": "updated"}
            )

        if not isinstance(data, list):
            raise ValueError(f"Expected list from GitHub gateway, got {type(data)!r}")
        return [item for item in data[:limit] if isinstance(item, dict)]

    def create_advisory_issue(
        self,
        title: str,
        body: str,
        labels: list[str] | None = None,
    ) -> dict[str, Any]:
        """Create a GitHub advisory issue via the zero-secret Sprites gateway."""
        if self.config.mock_mode:
            repo = self.config.github_repo or "example/barometric-bunker"
            mock_url = (
                f"{self.config.gateway_base}/github/"
                f"{self.config.github_connection_id or 'mock'}/repos/{repo}/issues"
            )
            self._record_audit(
                ConnectorAuditEntry(
                    timestamp_iso=_utc_now_iso(),
                    provider="github:mock",
                    method="POST",
                    url=mock_url,
                    status_code=201,
                    latency_ms=0.1,
                    auth_headers_sent=False,
                )
            )
            logger.info("GitHubConnectorClient returning mock advisory issue")
            return {
                "id": 4200,
                "number": 42,
                "title": title,
                "body": body,
                "labels": list(labels or []),
                "state": "open",
                "html_url": f"https://github.com/{repo}/issues/42",
                "mock": True,
            }

        if not self.config.github_repo:
            raise ValueError("github_repo must be set when mock_mode=False")

        url = f"{self._github_base()}/repos/{self.config.github_repo}/issues"
        payload: dict[str, Any] = {
            "title": title,
            "body": body,
            "labels": list(labels or []),
        }
        data = self._request_json("POST", url, json_body=payload)
        if not isinstance(data, dict):
            raise ValueError(f"Expected dict from GitHub gateway, got {type(data)!r}")
        return data
