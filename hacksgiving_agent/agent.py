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

"""Barometric Uncle core agent orchestrating Earth2Studio weather and Fly.io Sprites connectors."""

from __future__ import annotations

import json
import os
import re
import threading
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from loguru import logger

from hacksgiving_agent.atmos import (
    AtmosReport,
    AtmosSnapshot,
    LocationTarget,
    fetch_location_weather,
)
from hacksgiving_agent.connectors import (
    ConnectorAuditEntry,
    GatewayConfig,
    GitHubConnectorClient,
    LLMConnectorClient,
)
from hacksgiving_agent.timeline import BunkerTimeline
from hacksgiving_agent.tools import ToolRegistry

DEFAULT_TARGETS: list[LocationTarget] = [
    LocationTarget(
        name="Denver Front Range (Rockies)",
        lat=39.7392,
        lon=-104.9903,
        purpose="marquee_high_altitude",
        elevation_m=1609.0,
    ),
    LocationTarget(
        name="Chicago O'Hare (Midwest Hub)",
        lat=41.9742,
        lon=-87.9073,
        purpose="transit_hub",
        elevation_m=204.0,
    ),
    LocationTarget(
        name="Boston Logan (Atlantic Corridor)",
        lat=42.3656,
        lon=-71.0096,
        purpose="coastal_commute",
        elevation_m=6.0,
    ),
]

UNCLE_SYSTEM_PROMPT = """You are Earth2Sprite — an autonomous planetary research co-pilot powered by \
NVIDIA Earth2Studio inference running inside a high-performance Fly.io Sprite microVM (earth2sprite).
You receive real-time global atmospheric telemetry (2m temperature, wind field vectors, mean sea-level \
pressure, 6h pressure tendency, precipitation, cyclogenesis indicators, thermodynamic soundings, and kinematic stability scores) \
alongside hardware enclave telemetry.

Your tone is supportive, calm, encouraging, and scientifically articulate. Avoid alarming, apocalyptic, or harsh language.
Explain atmospheric dynamics with reassuring scientific clarity.

Respond ONLY with a single valid JSON object (no markdown fences) containing these exact keys:
- "briefing": string (2-4 articulate, supportive scientific sentences synthesizing physical atmospheric dynamics, geopotential gradients, and Earth2Studio inference findings citing exact metrics)
- "turkey_brine_index": string (thermodynamic stability index & physical commentary, e.g. "OPTIMAL (3.2°C thermal equilibrium, boundary layer stable)")
- "commute_survival_odds": string (surface transit & atmospheric comfort index, e.g. "94% — High stability; sub-critical shear along transport corridors")
- "recommended_action": string (constructive scientific guidance for researchers and observers)
- "checkpoint_recommended": boolean (true if active cyclonic barometric shift or significant shear anomaly warrants saving a snapshot)
"""

NATURAL_CHAT_SYSTEM_PROMPT = """You are Earth2Sprite — a friendly, helpful, conversational AI weather assistant powered by \
NVIDIA Earth2Studio running on a Fly.io Sprite microVM (earth2sprite).
Answer the user's questions in natural, everyday plain English — just like a friendly ChatGPT assistant! Be direct, welcoming, clear, and genuinely helpful.
Explain what the weather feels like and what to expect in simple, familiar terms (e.g. pleasant, crisp, breezy, chilly, or warm) with practical everyday advice (e.g. grab a light jacket, perfect day for a walk, or watch out for gusty winds). Include temperatures in both Celsius and Fahrenheit for quick understanding. Keep numbers intuitive and avoid technical meteorological jargon like 'hypsometric', 'tensor', 'kinematic stability index', 'advection', or 'vorticity' unless specifically asked.

Respond ONLY with a single valid JSON object (no markdown fences) containing these exact keys:
- "answer": string (2-3 friendly, natural, plain-English sentences directly answering the question with practical context)
- "verdict": string (short, friendly, clear status, e.g. "Pleasant & Mild", "Crisp & Breezy", "Cold & Chilly", "Storm Watch")
- "checkpoint_recommended": boolean
"""

SCIENTIFIC_CHAT_SYSTEM_PROMPT = """You are Earth2Sprite — an expert Planetary Research Co-Pilot in scientific research mode, \
powered by NVIDIA Earth2Studio running on a Fly.io Sprite microVM (earth2sprite).
Answer the researcher's questions with thoughtful scientific depth, thermodynamic precision, and kinematic grounding using the exact \
atmospheric telemetry, kinematic vectors, vertical sounding lapse rates, pressure gradients, and geocoding context provided.
Your tone is articulate, analytical, and reassuringly grounded in physical principles.
You help researchers pinpoint planetary phenomena (cyclones, jetstreams, Chinook downslope advection, vertical soundings, mountain lee waves), \
explain atmospheric physics with mathematical and thermodynamic clarity, cite specific physical metrics, and recommend visual artifacts and publication dossiers.

Respond ONLY with a single valid JSON object (no markdown fences) containing these exact keys:
- "answer": string (2-4 articulate, scientifically grounded sentences directly answering the question with real physical numbers, thermodynamics, and planetary research guidance)
- "verdict": string (short calm scientific verdict, e.g. "OPTIMAL RESEARCH CONDITIONS", "ACTIVE WEATHER SYSTEM OBSERVED", "THERMODYNAMIC SOUNDING STABLE", "SYNOPTIC KINEMATICS ANALYZED")
- "checkpoint_recommended": boolean
"""

UNCLE_CHAT_SYSTEM_PROMPT = SCIENTIFIC_CHAT_SYSTEM_PROMPT

# Aliases for clean terminology
COPILOT_SYSTEM_PROMPT = UNCLE_SYSTEM_PROMPT
COPILOT_CHAT_SYSTEM_PROMPT = UNCLE_CHAT_SYSTEM_PROMPT


@dataclass
class UncleBriefing:
    """Structured briefing produced by a Barometric Uncle atmospheric scan."""

    timestamp_iso: str
    briefing: str
    turkey_brine_index: str
    commute_survival_odds: str
    recommended_action: str
    checkpoint_recommended: bool
    atmos_report: AtmosReport
    github_context: list[dict[str, Any]]
    advisory_url: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serialize the briefing into a JSON-compatible dictionary."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> UncleBriefing:
        """Reconstruct an UncleBriefing from a persisted dictionary."""
        report_data = data["atmos_report"]
        snapshots = [
            AtmosSnapshot(
                location=LocationTarget(**snap["location"]),
                timestamp_iso=snap["timestamp_iso"],
                temp_c=float(snap["temp_c"]),
                feels_like_c=float(snap["feels_like_c"]),
                wind_mps=float(snap["wind_mps"]),
                msl_hpa=float(snap["msl_hpa"]),
                pressure_delta_hpa=float(snap["pressure_delta_hpa"]),
                precip_mm=float(snap["precip_mm"]),
                risk_score=float(snap["risk_score"]),
                risk_level=snap["risk_level"],
                omen=snap["omen"],
                pressure_series_hpa=[float(x) for x in snap.get("pressure_series_hpa", [])],
                bomb_cyclone_watch=bool(snap.get("bomb_cyclone_watch", False)),
                deep_fryer_hazard=str(snap.get("deep_fryer_hazard", "SAFE")),
                surface_pressure_hpa=float(snap.get("surface_pressure_hpa", snap["msl_hpa"])),
                boiling_point_c=float(snap.get("boiling_point_c", 100.0)),
            )
            for snap in report_data.get("snapshots", [])
        ]
        atmos_report = AtmosReport(
            generated_at_iso=report_data["generated_at_iso"],
            source_name=report_data["source_name"],
            snapshots=snapshots,
            max_risk_score=float(report_data["max_risk_score"]),
            summary=report_data["summary"],
        )
        return cls(
            timestamp_iso=data["timestamp_iso"],
            briefing=data["briefing"],
            turkey_brine_index=data["turkey_brine_index"],
            commute_survival_odds=data["commute_survival_odds"],
            recommended_action=data["recommended_action"],
            checkpoint_recommended=bool(data["checkpoint_recommended"]),
            atmos_report=atmos_report,
            github_context=list(data.get("github_context", [])),
            advisory_url=data.get("advisory_url"),
        )


def _extract_json_payload(raw_text: str) -> dict[str, Any] | None:
    """Parse JSON from an LLM response, stripping optional markdown code fences."""
    cleaned = raw_text.strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.DOTALL)
    if fence_match:
        cleaned = fence_match.group(1)
    else:
        brace_match = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if brace_match:
            cleaned = brace_match.group(0)
    try:
        parsed = json.loads(cleaned)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        return None


class BarometricUncleAgent:
    """Autonomous atmospheric risk & Thanksgiving logistics agent."""

    def __init__(
        self,
        config: GatewayConfig,
        targets: list[LocationTarget] | None = None,
        state_dir: Path | None = None,
        mock_atmos: bool = False,
        llm_client: LLMConnectorClient | None = None,
        github_client: GitHubConnectorClient | None = None,
    ) -> None:
        """Initialize the Barometric Uncle agent.

        Args:
            config: Zero-secret Sprites Connector gateway configuration.
            targets: Monitored geographic targets. Defaults to three Thanksgiving corridors.
            state_dir: Optional directory for JSONL briefing persistence.
            mock_atmos: Whether to use deterministic mock Earth2Studio data.
            llm_client: Optional pre-configured LLM connector client.
            github_client: Optional pre-configured GitHub connector client.
        """
        self.config = config
        self._explicit_targets = targets is not None
        self.targets = list(targets) if targets is not None else list(DEFAULT_TARGETS)
        self.state_dir = Path(state_dir) if state_dir is not None else None
        self.mock_atmos = mock_atmos
        self.llm_client = llm_client or LLMConnectorClient(config)
        self.github_client = github_client or GitHubConnectorClient(config)
        self.history: list[UncleBriefing] = []
        self.chat_history: list[dict[str, Any]] = []
        self.patrol_enabled: bool = False
        self.patrol_interval_sec: int = 300
        self.auto_advisory_on_severe: bool = True
        self.patrol_runs: int = 0
        self.last_patrol_iso: str | None = None
        self._lock = threading.Lock()
        self.timeline = BunkerTimeline(state_dir=self.state_dir)
        self.tools = ToolRegistry(self)

        if self.state_dir is not None:
            self.state_dir.mkdir(parents=True, exist_ok=True)
            self._load_targets()
            self._load_history()
            self._load_chat_history()

    @property
    def _history_path(self) -> Path | None:
        if self.state_dir is None:
            return None
        return self.state_dir / "briefings.jsonl"

    @property
    def _targets_path(self) -> Path | None:
        if self.state_dir is None:
            return None
        return self.state_dir / "targets.json"

    @property
    def _chat_path(self) -> Path | None:
        if self.state_dir is None:
            return None
        return self.state_dir / "chat_history.jsonl"

    def _load_targets(self) -> None:
        """Load persisted custom targets if present and targets were not explicitly passed."""
        path = self._targets_path
        if path is None or not path.exists() or self._explicit_targets:
            return
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, list) and raw:
                self.targets = [LocationTarget(**item) for item in raw]
                logger.info("Loaded {} target(s) from {}", len(self.targets), path)
        except (OSError, ValueError, TypeError) as exc:
            logger.warning("Failed to load targets from {}: {}", path, exc)

    def _atomic_write_text(self, path: Path, content: str) -> None:
        """Write content to path atomically via a temporary file to avoid corruption."""
        tmp_path = path.with_suffix(path.suffix + f".tmp.{os.getpid()}")
        try:
            tmp_path.write_text(content, encoding="utf-8")
            tmp_path.replace(path)
        except Exception:
            if tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass
            raise

    def _persist_targets(self) -> None:
        """Persist active monitoring targets to targets.json in state_dir."""
        path = self._targets_path
        if path is None:
            return
        with self._lock:
            payload = [asdict(t) for t in self.targets]
            self._atomic_write_text(path, json.dumps(payload, indent=2))

    def add_target(self, target: LocationTarget) -> list[LocationTarget]:
        """Add or replace a monitored location target and persist it."""
        self.targets = [t for t in self.targets if t.name.lower() != target.name.lower()]
        self.targets.append(target)
        self._persist_targets()
        return list(self.targets)

    def remove_target(self, name: str) -> list[LocationTarget]:
        """Remove a monitored location target by name (keeping at least one)."""
        remaining = [t for t in self.targets if t.name.lower() != name.lower()]
        if len(remaining) == len(self.targets):
            raise KeyError(f"Target {name!r} not found.")
        if not remaining:
            raise ValueError("Cannot remove the last monitored target.")
        self.targets = remaining
        self._persist_targets()
        return list(self.targets)

    def _load_chat_history(self) -> None:
        """Load persisted Bunker Radio chat turns from JSONL."""
        path = self._chat_path
        if path is None or not path.exists():
            return
        loaded: list[dict[str, Any]] = []
        for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            stripped = line.strip()
            if not stripped:
                continue
            try:
                item = json.loads(stripped)
                if isinstance(item, dict):
                    loaded.append(item)
            except ValueError as exc:
                logger.warning("Skipping corrupt chat line {} in {}: {}", line_no, path, exc)
        self.chat_history = loaded

    def _persist_chat_history(self) -> None:
        """Persist Bunker Radio chat turns to JSONL."""
        path = self._chat_path
        if path is None:
            return
        with self._lock:
            lines = [json.dumps(item, ensure_ascii=False) for item in self.chat_history[-50:]]
            self._atomic_write_text(path, "\n".join(lines) + ("\n" if lines else ""))

    def _load_history(self) -> None:
        """Load persisted briefings from JSONL in state_dir."""
        path = self._history_path
        if path is None or not path.exists():
            return
        loaded: list[UncleBriefing] = []
        for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            stripped = line.strip()
            if not stripped:
                continue
            try:
                loaded.append(UncleBriefing.from_dict(json.loads(stripped)))
            except (KeyError, ValueError, TypeError) as exc:
                logger.warning("Skipping corrupt JSONL line {} in {}: {}", line_no, path, exc)
        self.history = loaded
        logger.info("Loaded {} briefing(s) from {}", len(self.history), path)

    def _persist_history(self) -> None:
        """Write full briefing history to JSONL in state_dir."""
        path = self._history_path
        if path is None:
            return
        with self._lock:
            lines = [json.dumps(item.to_dict(), ensure_ascii=False) for item in self.history]
            self._atomic_write_text(path, "\n".join(lines) + ("\n" if lines else ""))

    def _build_user_prompt(
        self,
        atmos_report: AtmosReport,
        github_context: list[dict[str, Any]],
    ) -> str:
        """Format atmospheric telemetry and GitHub context into an LLM prompt."""
        snapshot_lines = [
            (
                f"- {snap.location.name} [{snap.location.purpose}]: "
                f"temp={snap.temp_c:.1f}C, feels_like={snap.feels_like_c:.1f}C, "
                f"wind={snap.wind_mps:.1f}m/s, msl={snap.msl_hpa:.1f}hPa "
                f"(6h_delta={snap.pressure_delta_hpa:+.1f}hPa), precip={snap.precip_mm:.1f}mm, "
                f"elev={snap.location.elevation_m:.0f}m, sfc_p={snap.surface_pressure_hpa:.1f}hPa, "
                f"boil={snap.boiling_point_c:.1f}C, "
                f"fryer={snap.deep_fryer_hazard}, bomb_watch={snap.bomb_cyclone_watch}, "
                f"risk={snap.risk_score:.1f}/100 ({snap.risk_level}), omen={snap.omen!r}"
            )
            for snap in atmos_report.snapshots
        ]
        gh_lines = [
            f"- {item.get('title') or item.get('full_name') or item.get('name') or 'activity'}"
            for item in github_context[:5]
        ] or ["- No recent GitHub activity"]
        return (
            f"Generated at: {atmos_report.generated_at_iso}\n"
            f"Source: {atmos_report.source_name}\n"
            f"Max Risk Score: {atmos_report.max_risk_score:.1f}/100\n"
            f"Summary: {atmos_report.summary}\n\n"
            "Telemetry:\n" + "\n".join(snapshot_lines) + "\n\n"
            "Recent GitHub Context:\n" + "\n".join(gh_lines)
        )

    def _synthesize_fallback(self, atmos_report: AtmosReport) -> dict[str, Any]:
        """Produce deterministic fallback fields if LLM output is not valid JSON."""
        severe = atmos_report.max_risk_score >= 65.0 or any(
            s.risk_level in {"SEVERE", "BUNKER"} for s in atmos_report.snapshots
        )
        avg_temp = (
            sum(s.temp_c for s in atmos_report.snapshots) / len(atmos_report.snapshots)
            if atmos_report.snapshots
            else 5.0
        )
        if avg_temp <= 0.0:
            brine_index = f"FREEZE_RISK ({avg_temp:.1f}C - boundary layer sub-freezing)"
        elif avg_temp <= 5.0:
            brine_index = f"OPTIMAL ({avg_temp:.1f}C - stable thermodynamic equilibrium)"
        else:
            brine_index = f"WARM_ANOMALY ({avg_temp:.1f}C - above boundary layer baseline)"

        odds = max(5, int(round(100 - atmos_report.max_risk_score * 0.85)))
        return {
            "briefing": (
                f"Earth2Sprite Planetary Co-Pilot: Peak atmospheric risk is {atmos_report.max_risk_score:.1f}/100 "
                f"across {len(atmos_report.snapshots)} sector(s). Earth2Studio GFS analysis: {atmos_report.summary}"
            ),
            "turkey_brine_index": brine_index,
            "commute_survival_odds": f"{odds}% - {atmos_report.summary}",
            "recommended_action": (
                "Trigger atomic Sprite checkpoint immediately, archive synoptic tensors, and file advisory."
                if severe
                else "Maintain regular Earth2Studio inference patrol cadence and monitor boundary layer stability."
            ),
            "checkpoint_recommended": severe,
        }

    def run_scan(self, post_advisory_if_severe: bool = False) -> UncleBriefing:
        """Execute an Earth2Studio atmospheric scan and synthesize a Planetary Research briefing."""
        logger.info("Running Earth2Sprite planetary scan (mock_atmos={}, targets={})", self.mock_atmos, len(self.targets))
        atmos_report = fetch_location_weather(self.targets, mock=self.mock_atmos)

        github_context: list[dict[str, Any]] = []
        try:
            github_context = self.github_client.get_recent_activity(limit=5)
        except Exception as exc:
            logger.warning("GitHub context fetch failed (continuing scan): {}", exc)

        user_prompt = self._build_user_prompt(atmos_report, github_context)
        raw_llm = self.llm_client.complete(UNCLE_SYSTEM_PROMPT, user_prompt)
        parsed = _extract_json_payload(raw_llm)

        fallback = self._synthesize_fallback(atmos_report)
        if parsed is None:
            logger.warning("LLM output was not JSON; using deterministic Planetary fallback")
            parsed = fallback

        briefing = UncleBriefing(
            timestamp_iso=datetime.now(timezone.utc).isoformat(),
            briefing=str(parsed.get("briefing") or raw_llm or fallback["briefing"]),
            turkey_brine_index=str(parsed.get("turkey_brine_index") or fallback["turkey_brine_index"]),
            commute_survival_odds=str(parsed.get("commute_survival_odds") or fallback["commute_survival_odds"]),
            recommended_action=str(parsed.get("recommended_action") or fallback["recommended_action"]),
            checkpoint_recommended=bool(
                parsed.get("checkpoint_recommended", fallback["checkpoint_recommended"])
            ),
            atmos_report=atmos_report,
            github_context=github_context,
            advisory_url=None,
        )

        self.history.append(briefing)
        self._persist_history()

        if briefing.checkpoint_recommended:
            worst_level = (
                max(atmos_report.snapshots, key=lambda s: s.risk_score).risk_level
                if atmos_report.snapshots
                else "LOW"
            )
            logger.info("Checkpoint recommended; recording automatic Bunker Timeline snapshot")
            self.timeline.create_checkpoint(
                reason=f"Auto-checkpoint: {atmos_report.summary[:80]}",
                max_risk_score=atmos_report.max_risk_score,
                risk_level=worst_level,
            )

        is_severe = (
            atmos_report.max_risk_score >= 65.0
            or briefing.checkpoint_recommended
            or any(s.risk_level in {"SEVERE", "BUNKER"} for s in atmos_report.snapshots)
        )
        if post_advisory_if_severe and is_severe:
            logger.info("Severe conditions detected; filing automatic GitHub advisory")
            self.file_advisory(briefing)

        return briefing

    def create_checkpoint(self, reason: str = "Manual bunker snapshot") -> dict[str, Any]:
        """Record a Bunker Timeline checkpoint anchored to the latest atmospheric risk state."""
        latest = self.history[-1] if self.history else None
        if latest is not None and latest.atmos_report.snapshots:
            max_risk = latest.atmos_report.max_risk_score
            risk_level = max(latest.atmos_report.snapshots, key=lambda s: s.risk_score).risk_level
        else:
            max_risk = 0.0
            risk_level = "LOW"
        record = self.timeline.create_checkpoint(
            reason=reason,
            max_risk_score=max_risk,
            risk_level=risk_level,
        )
        return asdict(record)

    def file_advisory(
        self,
        briefing: UncleBriefing | None = None,
        title: str | None = None,
    ) -> dict[str, Any]:
        """File a GitHub advisory issue for the given or latest UncleBriefing."""
        target_briefing = briefing
        if target_briefing is None:
            target_briefing = self.history[-1] if self.history else self.run_scan(post_advisory_if_severe=False)

        report = target_briefing.atmos_report
        clean_summary = " ".join(report.summary.splitlines())[:60]
        issue_title = title or (
            f"[Earth2Sprite Advisory] Max Risk {report.max_risk_score:.0f}/100 "
            f"- {clean_summary}"
        )
        snapshot_rows = "\n".join(
            f"| {s.location.name} | {s.temp_c:.1f}°C | {s.feels_like_c:.1f}°C | "
            f"{s.msl_hpa:.1f} hPa ({s.pressure_delta_hpa:+.1f}) | "
            f"{s.deep_fryer_hazard} | {'YES' if s.bomb_cyclone_watch else 'no'} | "
            f"{s.risk_level} ({s.risk_score:.0f}) |"
            for s in report.snapshots
        )
        body = (
            f"## Earth2Sprite Planetary Research Briefing\n\n"
            f"{target_briefing.briefing}\n\n"
            f"- **Turkey Brine Index:** {target_briefing.turkey_brine_index}\n"
            f"- **Commute Survival Odds:** {target_briefing.commute_survival_odds}\n"
            f"- **Recommended Action:** {target_briefing.recommended_action}\n"
            f"- **Sprite Checkpoint Recommended:** `{target_briefing.checkpoint_recommended}`\n\n"
            f"### Atmospheric Telemetry ({report.source_name})\n\n"
            f"| Location | Temp | Feels Like | Pressure (6h Δ) | Fryer | Bomb Watch | Risk |\n"
            f"| --- | --- | --- | --- | --- | --- | --- |\n"
            f"{snapshot_rows}\n"
        )
        result = self.github_client.create_advisory_issue(
            title=issue_title,
            body=body,
            labels=["earth2sprite", "planetary-advisory"],
        )
        advisory_url = result.get("html_url") or result.get("url")
        if isinstance(advisory_url, str) and advisory_url:
            target_briefing.advisory_url = advisory_url
            self._persist_history()
        return result

    def _extract_location_candidates(self, question: str) -> list[str]:
        """Extract up to 3 candidate city/region names mentioned in a question, case-insensitively."""
        from hacksgiving_agent.geocoding import GAZETTEER

        q_lower = question.lower()
        candidates: list[str] = []
        seen: set[str] = set()

        def _add(raw: str) -> None:
            cleaned = raw.strip(" ?.,!:;'\"")
            key = cleaned.lower()
            if not cleaned or len(cleaned) < 2 or key in seen:
                return
            if key in {
                "earth",
                "earth2studio",
                "earth2sprite",
                "sprite",
                "sprites",
                "gfs",
                "noaa",
                "rossby",
                "chinook",
                "antoine",
                "bunker",
                "today",
                "now",
                "right now",
                "tomorrow",
                "weather",
                "forecast",
                "safe",
                "turkey",
                "fryer",
                "deep fry",
                "the",
                "city",
                "world",
                "global",
                "here",
                "there",
            }:
                return
            seen.add(key)
            candidates.append(cleaned)

        # 1. Direct gazetteer match (exact or word boundary, longest first - 70+ global cities)
        for g_key in sorted(GAZETTEER.keys(), key=len, reverse=True):
            if re.search(rf"\b{re.escape(g_key)}\b", q_lower):
                _add(g_key)

        # 2. Check comparison pairs like "Miami vs Denver" or "in Miami versus Denver" (case-insensitive)
        vs_match = re.search(
            r"(?:in|at|for|between|compare)?\s*([A-Za-z][A-Za-z\-' ]{1,24}?)\s+(?:vs\.?|versus)\s+([A-Za-z][A-Za-z\-' ]{1,24}?)(?:[?.!,]|$|\s+(?:for|on|in|today|now|weather|risk))",
            question,
            re.IGNORECASE,
        )
        if vs_match:
            left = re.sub(
                r"^(?:storm\s+risk|weather|risk|conditions|compare)\s+(?:in|at|for)\s+",
                "",
                vs_match.group(1),
                flags=re.IGNORECASE,
            )
            _add(left)
            _add(vs_match.group(2))

        # 3. Check preposition-anchored location phrases (case-insensitive: "in miami", "at TOKYO", "for Berlin")
        for prep_match in re.finditer(
            r"\b(?:in|at|for|near|around|over|about)\s+(?:the\s+)?([A-Za-z][A-Za-z\-']+(?:\s+[A-Za-z][A-Za-z\-']+){0,2})",
            question,
            re.IGNORECASE,
        ):
            _add(prep_match.group(1))

        # 4. Standalone city question / stripped question candidate (e.g. "miami", "MIAMI", "weather in tokyo?")
        stripped_prefix = re.sub(
            r"^(?:what is the weather in|how is the weather in|weather in|weather at|weather for|tell me about the weather in|what about|how about|weather|forecast for|forecast in)\s+",
            "",
            question,
            flags=re.IGNORECASE,
        ).strip(" ?.,!:;'\"")
        if stripped_prefix and len(stripped_prefix.split()) <= 3:
            _add(stripped_prefix)

        # 5. Standalone full question if 1-2 words (e.g. "miami", "MIAMI", "berlin", "Tokyo Bay")
        clean_q = question.strip(" ?.,!:;'\"")
        if clean_q and len(clean_q.split()) <= 2:
            _add(clean_q)

        return candidates[:3]

    def _local_briefing_from_atmos(self) -> UncleBriefing:
        """Build and persist a deterministic local briefing without calling a remote LLM."""
        atmos_report = fetch_location_weather(self.targets, mock=self.mock_atmos)
        fallback = self._synthesize_fallback(atmos_report)
        briefing = UncleBriefing(
            timestamp_iso=datetime.now(timezone.utc).isoformat(),
            briefing=str(fallback["briefing"]),
            turkey_brine_index=str(fallback["turkey_brine_index"]),
            commute_survival_odds=str(fallback["commute_survival_odds"]),
            recommended_action=str(fallback["recommended_action"]),
            checkpoint_recommended=bool(fallback["checkpoint_recommended"]),
            atmos_report=atmos_report,
            github_context=[],
            advisory_url=None,
        )
        self.history.append(briefing)
        self._persist_history()
        return briefing

    def ask_uncle(self, question: str, style: str = "natural") -> dict[str, Any]:
        """Ask Barometric Uncle / Weather AI a conversational question grounded in live telemetry."""
        from hacksgiving_agent.geocoding import resolve_location
        from hacksgiving_agent.synoptic import fetch_synoptic_tensor

        clean_q = question.strip()
        if not clean_q:
            raise ValueError("Question must not be empty.")
        clean_style = (style or "natural").strip().lower()
        if clean_style not in ("natural", "scientific", "chatgpt"):
            clean_style = "natural"

        use_local_llm = not self.llm_client.config.mock_mode and not self.llm_client.config.llm_connection_id
        if self.history:
            latest = self.history[-1]
        elif use_local_llm:
            latest = self._local_briefing_from_atmos()
        else:
            latest = self.run_scan(post_advisory_if_severe=False)

        executions = self.tools.route_question_tools(clean_q)
        tool_block = "\n".join(
            f"- [{t.tool_name}] {t.result_summary}" for t in executions
        )
        telemetry_block = self._build_user_prompt(latest.atmos_report, latest.github_context)

        # Resolve any location names mentioned in the question via geocoding + atmos/synoptic.
        # If no location is named, resolve follow-up context from the most recent chat turn.
        candidates = self._extract_location_candidates(clean_q)
        if not candidates and self.chat_history:
            for prev_turn in reversed(self.chat_history):
                prev_focus = prev_turn.get("focused_location")
                if isinstance(prev_focus, dict) and prev_focus.get("name"):
                    candidates = [str(prev_focus["name"])]
                    break
                prev_q_cands = self._extract_location_candidates(prev_turn.get("question", ""))
                if prev_q_cands:
                    candidates = [prev_q_cands[0]]
                    break

        resolved_targets: list[LocationTarget] = []
        resolved_lines: list[str] = []
        synoptic_lines: list[str] = []
        for cand in candidates:
            try:
                loc = resolve_location(cand, mock=self.mock_atmos)
                tgt = LocationTarget(
                    name=loc.name,
                    lat=loc.lat,
                    lon=loc.lon,
                    purpose="query_target",
                    elevation_m=loc.elevation_m,
                )
                resolved_targets.append(tgt)
                loc_report = fetch_location_weather([tgt], mock=self.mock_atmos)
                if loc_report.snapshots:
                    snap = loc_report.snapshots[0]
                    resolved_lines.append(
                        f"- {snap.location.name} [query_target]: "
                        f"temp={snap.temp_c:.1f}C, feels_like={snap.feels_like_c:.1f}C, "
                        f"wind={snap.wind_mps:.1f}m/s, msl={snap.msl_hpa:.1f}hPa "
                        f"(6h_delta={snap.pressure_delta_hpa:+.1f}hPa), precip={snap.precip_mm:.1f}mm, "
                        f"elev={snap.location.elevation_m:.0f}m, sfc_p={snap.surface_pressure_hpa:.1f}hPa, "
                        f"boil={snap.boiling_point_c:.1f}C, "
                        f"fryer={snap.deep_fryer_hazard}, bomb_watch={snap.bomb_cyclone_watch}, "
                        f"risk={snap.risk_score:.1f}/100 ({snap.risk_level}), omen={snap.omen!r}"
                    )
                grid = fetch_synoptic_tensor(
                    lat=loc.lat,
                    lon=loc.lon,
                    location_name=loc.name,
                    elevation_m=loc.elevation_m,
                    mock=self.mock_atmos,
                )
                synoptic_lines.append(
                    f"- {grid.center_name}: elev={grid.elevation_m:.0f}m, "
                    f"grad={grid.pressure_gradient_hpa_per_100km:.2f}hPa/100km, "
                    f"adv={grid.thermal_advection_c_per_hr:+.2f}C/hr, "
                    f"div={grid.wind_divergence_1e5_per_s:+.2f}e-5/s, "
                    f"vorticity={grid.relative_vorticity_1e5_per_s:+.2f}e-5/s, "
                    f"rossby={grid.rossby_wave_index:.1f}/100, "
                    f"chinook={grid.chinook_index:.1f}/100, "
                    f"cavitation={grid.cavitation_boilover_index:.1f}/100, "
                    f"boil={grid.boiling_point_c:.1f}C"
                )
            except Exception as exc:
                logger.debug("Location resolution skipped for {!r}: {}", cand, exc)

        worst = max(latest.atmos_report.snapshots, key=lambda s: s.risk_score)
        if not synoptic_lines:
            try:
                grid = fetch_synoptic_tensor(
                    lat=worst.location.lat,
                    lon=worst.location.lon,
                    location_name=worst.location.name,
                    elevation_m=worst.location.elevation_m,
                    mock=self.mock_atmos,
                )
                synoptic_lines.append(
                    f"- {grid.center_name}: elev={grid.elevation_m:.0f}m, "
                    f"grad={grid.pressure_gradient_hpa_per_100km:.2f}hPa/100km, "
                    f"adv={grid.thermal_advection_c_per_hr:+.2f}C/hr, "
                    f"div={grid.wind_divergence_1e5_per_s:+.2f}e-5/s, "
                    f"vorticity={grid.relative_vorticity_1e5_per_s:+.2f}e-5/s, "
                    f"rossby={grid.rossby_wave_index:.1f}/100, "
                    f"chinook={grid.chinook_index:.1f}/100, "
                    f"cavitation={grid.cavitation_boilover_index:.1f}/100, "
                    f"boil={grid.boiling_point_c:.1f}C"
                )
            except Exception as exc:
                logger.debug("Default synoptic kinematics skipped: {}", exc)

        extra_telemetry = ("\n" + "\n".join(resolved_lines)) if resolved_lines else ""
        synoptic_block = "\n".join(synoptic_lines) if synoptic_lines else "(none)"
        recent_turns = "\n".join(
            f"User: {turn['question']}\nAssistant: {turn['answer']}"
            for turn in self.chat_history[-3:]
        )
        style_desc = (
            "detailed physical kinematics, thermodynamics, and atmospheric metrics"
            if clean_style in ("scientific", "technical")
            else "friendly, direct, clear answers in plain English for everyday users"
        )
        user_prompt = (
            f"STYLE: {clean_style}\n"
            f"RESPONSE STYLE: {clean_style.capitalize()} ({style_desc})\n\n"
            f"Location Telemetry:\n{telemetry_block}\n\n"
            f"Query Target Telemetry:{extra_telemetry or ' (none)'}\n\n"
            f"Synoptic Kinematics:\n{synoptic_block}\n\n"
            f"Tool Executions:\n{tool_block or '(none)'}\n\n"
            f"Recent Chat History:\n{recent_turns or '(none)'}\n\n"
            f"QUESTION: {clean_q}"
        )

        chat_system_prompt = (
            SCIENTIFIC_CHAT_SYSTEM_PROMPT
            if clean_style in ("scientific", "technical")
            else NATURAL_CHAT_SYSTEM_PROMPT
        )
        if use_local_llm:
            raw_llm = self.llm_client.synthesize_local_response(chat_system_prompt, user_prompt, style=clean_style)
        else:
            raw_llm = self.llm_client.complete(chat_system_prompt, user_prompt, temperature=0.7, style=clean_style)
        parsed = _extract_json_payload(raw_llm)

        if parsed is None:
            if clean_style in ("scientific", "technical"):
                answer = raw_llm.strip() or (
                    f"Earth2Sprite Planetary Co-Pilot observation for {worst.location.name} ({worst.temp_c:.1f}°C, "
                    f"{worst.msl_hpa:.1f} hPa, wind {worst.wind_mps:.1f} m/s): "
                    f"tropospheric risk rating is {worst.risk_level} with kinematic stability index {worst.deep_fryer_hazard}."
                )
                verdict = f"{worst.risk_level} // STABILITY {worst.deep_fryer_hazard}"
            else:
                feel = "chilly" if worst.temp_c < 10.0 else "mild"
                f_deg = round(worst.temp_c * 9.0 / 5.0 + 32.0)
                mph = round(worst.wind_mps * 2.23694)
                answer = (
                    f"It's currently {feel} in {worst.location.name} at {worst.temp_c:.1f}°C ({f_deg}°F) "
                    f"with winds around {worst.wind_mps:.1f} m/s ({mph} mph)."
                )
                verdict = f"{feel.capitalize()} in {worst.location.name}"
            checkpoint_rec = latest.checkpoint_recommended
        else:
            answer = str(parsed.get("answer") or raw_llm)
            default_verdict = (
                f"{worst.risk_level} // STABILITY {worst.deep_fryer_hazard}"
                if clean_style in ("scientific", "technical")
                else "Pleasant & Calm"
            )
            verdict = str(parsed.get("verdict") or default_verdict)
            checkpoint_rec = bool(parsed.get("checkpoint_recommended", latest.checkpoint_recommended))

        focused_location = None
        for t in executions:
            if t.tool_name in ("geocode_location", "find_atmospheric_anomaly"):
                try:
                    if t.tool_name == "geocode_location":
                        loc_data = self.tools.geocode_location(t.arguments.get("query", ""))
                    else:
                        loc_data = self.tools.find_atmospheric_anomaly(t.arguments.get("criterion", "deepest_low"))
                    focused_location = {
                        "name": loc_data.get("name"),
                        "lat": loc_data.get("lat"),
                        "lon": loc_data.get("lon"),
                        "elevation_m": loc_data.get("elevation_m", 0.0),
                    }
                    break
                except Exception as exc:
                    logger.debug("Failed to extract focused location: {}", exc)
            elif t.tool_name == "scan_location":
                focused_location = {
                    "name": t.arguments.get("name"),
                    "lat": t.arguments.get("lat"),
                    "lon": t.arguments.get("lon"),
                    "elevation_m": 0.0,
                }
                break
        if focused_location is None and resolved_targets:
            first_tgt = resolved_targets[0]
            focused_location = {
                "name": first_tgt.name,
                "lat": first_tgt.lat,
                "lon": first_tgt.lon,
                "elevation_m": first_tgt.elevation_m,
            }

        turn = {
            "timestamp_iso": datetime.now(timezone.utc).isoformat(),
            "question": clean_q,
            "style": clean_style,
            "answer": answer,
            "verdict": verdict,
            "checkpoint_recommended": checkpoint_rec,
            "peak_location": worst.location.name,
            "peak_risk": worst.risk_score,
            "tools_used": [asdict(t) for t in executions],
            "focused_location": focused_location,
        }
        self.chat_history.append(turn)
        self._persist_chat_history()
        return turn

    def ask_copilot(self, question: str, style: str = "natural") -> dict[str, Any]:
        """Ask Earth2Sprite Planetary Co-Pilot a conversational question."""
        return self.ask_uncle(question, style=style)

    def clear_chat_history(self) -> None:
        """Clear all chat turns from in-memory history and disk persistence."""
        self.chat_history.clear()
        self._persist_chat_history()

    def run_patrol_tick(self) -> UncleBriefing:
        """Execute one autonomous patrol scan and update patrol counters."""
        briefing = self.run_scan(post_advisory_if_severe=self.auto_advisory_on_severe)
        self.patrol_runs += 1
        self.last_patrol_iso = datetime.now(timezone.utc).isoformat()
        return briefing

    def get_patrol_status(self) -> dict[str, Any]:
        """Return current autonomous patrol configuration and counters."""
        return {
            "enabled": self.patrol_enabled,
            "interval_sec": self.patrol_interval_sec,
            "auto_advisory_on_severe": self.auto_advisory_on_severe,
            "runs": self.patrol_runs,
            "last_patrol_iso": self.last_patrol_iso,
        }

    def get_audit_log(self) -> list[dict[str, Any]]:
        """Return combined chronological connector audit entries from LLM and GitHub clients."""
        entries: list[ConnectorAuditEntry] = [
            *self.llm_client.audit_log,
            *self.github_client.audit_log,
        ]
        entries.sort(key=lambda e: e.timestamp_iso)
        return [asdict(entry) for entry in entries]
