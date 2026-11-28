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

"""Deterministic multi-tool router for Barometric Uncle Bunker Radio."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from loguru import logger

from hacksgiving_agent.atmos import LocationTarget, fetch_location_weather

_FRYER_SEVERITY_RANK: dict[str, int] = {
    "SAFE": 0,
    "CAUTION": 1,
    "HIGH": 2,
    "ABORT": 3,
    "EXTREME": 4,
}


@dataclass
class ToolExecution:
    """Auditable record of a single deterministic tool invocation."""

    tool_name: str
    arguments: dict[str, Any]
    result_summary: str
    timestamp_iso: str


class ToolRegistry:
    """Registry and keyword router for Barometric Uncle's 6 auditable tools."""

    def __init__(self, agent: Any) -> None:
        """Initialize the tool registry bound to a BarometricUncleAgent instance."""
        self.agent = agent

    def _now_iso(self) -> str:
        return datetime.now(timezone.utc).isoformat()

    def scan_location(self, name: str, lat: float, lon: float) -> dict[str, Any]:
        """Run an ad-hoc atmospheric scan for a single geographic coordinate."""
        target = LocationTarget(name=name, lat=float(lat), lon=float(lon), purpose="ad_hoc")
        report = fetch_location_weather([target], mock=bool(getattr(self.agent, "mock_atmos", False)))
        if not report.snapshots:
            return {"location": name, "error": "No atmospheric snapshot returned"}
        snap = report.snapshots[0]
        return {
            "location": snap.location.name,
            "lat": snap.location.lat,
            "lon": snap.location.lon,
            "temp_c": snap.temp_c,
            "feels_like_c": snap.feels_like_c,
            "wind_mps": snap.wind_mps,
            "msl_hpa": snap.msl_hpa,
            "pressure_delta_hpa": snap.pressure_delta_hpa,
            "precip_mm": snap.precip_mm,
            "risk_score": snap.risk_score,
            "risk_level": snap.risk_level,
            "deep_fryer_hazard": snap.deep_fryer_hazard,
            "bomb_cyclone_watch": snap.bomb_cyclone_watch,
            "omen": snap.omen,
        }

    def compare_locations(self) -> dict[str, Any]:
        """Rank watchlist cities by Deep Fryer safety and barometric stability."""
        history = getattr(self.agent, "history", [])
        if history:
            snapshots = list(history[-1].atmos_report.snapshots)
        else:
            report = fetch_location_weather(
                self.agent.targets,
                mock=bool(getattr(self.agent, "mock_atmos", False)),
            )
            snapshots = list(report.snapshots)

        ranked_snaps = sorted(
            snapshots,
            key=lambda s: (
                _FRYER_SEVERITY_RANK.get(s.deep_fryer_hazard.upper(), 2),
                abs(s.pressure_delta_hpa),
                s.risk_score,
            ),
        )
        ranked = [
            {
                "rank": idx + 1,
                "location": s.location.name,
                "deep_fryer_hazard": s.deep_fryer_hazard,
                "pressure_delta_hpa": s.pressure_delta_hpa,
                "msl_hpa": s.msl_hpa,
                "temp_c": s.temp_c,
                "wind_mps": s.wind_mps,
                "risk_score": s.risk_score,
                "risk_level": s.risk_level,
            }
            for idx, s in enumerate(ranked_snaps)
        ]
        return {
            "count": len(ranked),
            "safest": ranked[0] if ranked else None,
            "riskiest": ranked[-1] if ranked else None,
            "ranked": ranked,
        }

    def check_github_activity(self, limit: int = 5) -> dict[str, Any]:
        """Fetch recent GitHub repository activity via the zero-secret connector."""
        try:
            items = self.agent.github_client.get_recent_activity(limit=limit)
        except Exception as exc:
            logger.warning("Tool check_github_activity failed: {}", exc)
            return {"count": 0, "items": [], "error": str(exc)}
        titles = [
            str(item.get("title") or item.get("full_name") or item.get("name") or "activity")
            for item in items[:limit]
        ]
        return {"count": len(items), "titles": titles, "items": items[:limit]}

    def file_github_advisory(self, title: str | None = None) -> dict[str, Any]:
        """File a GitHub weather advisory issue via the agent's connector."""
        try:
            result = self.agent.file_advisory(title=title)
        except TypeError:
            result = self.agent.file_advisory()
        return {
            "advisory_url": result.get("html_url") or result.get("url"),
            "title": title or result.get("title"),
            "result": result,
        }

    def create_bunker_checkpoint(self, reason: str) -> dict[str, Any]:
        """Create a Bunker Timeline checkpoint snapshot."""
        return self.agent.create_checkpoint(reason=reason)

    def synoptic_analysis(self, target: str = "denver") -> dict[str, Any]:
        """Analyze 11x11 synoptic tensor, pressure gradient, advection, and Chinook index."""
        from hacksgiving_agent.synoptic import fetch_synoptic_tensor

        key = target.lower().strip()
        lat, lon, name, elev = 39.7392, -104.9903, "Denver Front Range (Rockies)", 1609.0
        if "chicago" in key:
            lat, lon, name, elev = 41.9742, -87.9073, "Chicago O'Hare (Midwest Hub)", 204.0
        elif "boston" in key or "corridor" in key:
            lat, lon, name, elev = 42.3656, -71.0096, "Boston Logan (Atlantic Corridor)", 6.0
        else:
            matched = next(
                (
                    t
                    for t in getattr(self.agent, "targets", [])
                    if key in t.name.lower() or t.name.lower() in key
                ),
                None,
            )
            if matched:
                lat, lon, name, elev = matched.lat, matched.lon, matched.name, matched.elevation_m

        grid = fetch_synoptic_tensor(
            lat=lat,
            lon=lon,
            location_name=name,
            elevation_m=elev,
            mock=bool(getattr(self.agent, "mock_atmos", False)),
        )
        return {
            "center_name": grid.center_name,
            "elevation_m": grid.elevation_m,
            "pressure_gradient_hpa_per_100km": grid.pressure_gradient_hpa_per_100km,
            "thermal_advection_c_per_hr": grid.thermal_advection_c_per_hr,
            "wind_divergence_1e5_per_s": grid.wind_divergence_1e5_per_s,
            "cavitation_boilover_index": grid.cavitation_boilover_index,
            "chinook_index": getattr(grid, "chinook_index", 0.0),
            "boiling_point_c": getattr(grid, "boiling_point_c", 100.0),
        }

    def geocode_location(self, query: str) -> dict[str, Any]:
        """Geocode any named region, landmark, mountain, or coordinate pair."""
        from hacksgiving_agent.geocoding import resolve_location

        mock_mode = bool(getattr(self.agent, "mock_atmos", False))
        res = resolve_location(query, mock=mock_mode)
        return res.to_dict()

    def find_atmospheric_anomaly(self, criterion: str = "deepest_low") -> dict[str, Any]:
        """Scan global atmosphere for regional extremes (deepest low, strongest wind, thermal advection)."""
        from hacksgiving_agent.geocoding import find_global_atmospheric_anomaly

        mock_mode = bool(getattr(self.agent, "mock_atmos", False))
        res = find_global_atmospheric_anomaly(criterion=criterion, mock=mock_mode)
        return res.to_dict()

    def generate_research_dossier(self, target: str = "denver") -> dict[str, Any]:
        """Compile a 2-page publication-grade PDF dossier and scientific artifacts."""
        from hacksgiving_agent.dossier import generate_dossier_pdf
        from hacksgiving_agent.geocoding import resolve_location
        from hacksgiving_agent.synoptic import fetch_synoptic_tensor

        loc = resolve_location(target, mock=bool(getattr(self.agent, "mock_atmos", False)))
        grid = fetch_synoptic_tensor(
            lat=loc.lat,
            lon=loc.lon,
            location_name=loc.name,
            elevation_m=loc.elevation_m,
            mock=bool(getattr(self.agent, "mock_atmos", False)),
        )
        pdf_bytes = generate_dossier_pdf(target_name=loc.name, synoptic_grid=grid)
        return {
            "target": loc.name,
            "lat": loc.lat,
            "lon": loc.lon,
            "elevation_m": loc.elevation_m,
            "pdf_size_bytes": len(pdf_bytes),
            "status": "compiled",
            "download_url": f"/api/reports/download.pdf?target={target}",
        }

    def route_question_tools(self, question: str) -> list[ToolExecution]:
        """Inspect a Bunker Radio question, execute relevant tools, and return audit records."""
        q_lower = question.lower()
        executions: list[ToolExecution] = []

        # 1. Explicit coordinate scan: e.g. "scan Denver 39.74 -104.99"
        coord_match = re.search(
            r"scan\s+([a-zA-Z0-9_\- ]{2,30}?)\s+(-?\d+(?:\.\d+)?)\s*[, ]\s*(-?\d+(?:\.\d+)?)",
            question,
            re.IGNORECASE,
        )
        if coord_match:
            loc_name = coord_match.group(1).strip()
            lat = float(coord_match.group(2))
            lon = float(coord_match.group(3))
            if -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0:
                res = self.scan_location(loc_name, lat, lon)
                summary = (
                    f"{res.get('location')}: {res.get('temp_c', 0):.1f}C, "
                    f"{res.get('msl_hpa', 0):.1f}hPa, fryer={res.get('deep_fryer_hazard')}, "
                    f"risk={res.get('risk_level')} ({res.get('risk_score', 0):.0f}/100)"
                )
                executions.append(
                    ToolExecution(
                        tool_name="scan_location",
                        arguments={"name": loc_name, "lat": lat, "lon": lon},
                        result_summary=summary,
                        timestamp_iso=self._now_iso(),
                    )
                )

        # 2. Compare watchlist locations / fryer safety / barometric stability
        if any(
            kw in q_lower
            for kw in (
                "compare",
                "best city",
                "safest",
                "rank",
                "fryer",
                "fry",
                "turkey",
                "brine",
                "barometric",
                "pressure",
            )
        ):
            res = self.compare_locations()
            safest = res.get("safest")
            riskiest = res.get("riskiest")
            if safest and riskiest:
                summary = (
                    f"Safest: {safest['location']} (fryer={safest['deep_fryer_hazard']}, "
                    f"6h_delta={safest['pressure_delta_hpa']:+.1f}hPa, risk={safest['risk_score']:.0f}). "
                    f"Riskiest: {riskiest['location']} (fryer={riskiest['deep_fryer_hazard']}, "
                    f"risk={riskiest['risk_score']:.0f})."
                )
            else:
                summary = "No watchlist locations available to compare."
            executions.append(
                ToolExecution(
                    tool_name="compare_locations",
                    arguments={},
                    result_summary=summary,
                    timestamp_iso=self._now_iso(),
                )
            )

        # 3. GitHub activity check
        if any(kw in q_lower for kw in ("github", "repo", "commit", "issue", "pr", "activity")):
            res = self.check_github_activity(limit=5)
            titles = res.get("titles", [])
            summary = (
                f"Fetched {res.get('count', 0)} GitHub item(s): " + "; ".join(titles[:3])
                if titles
                else f"Fetched {res.get('count', 0)} GitHub item(s)."
            )
            executions.append(
                ToolExecution(
                    tool_name="check_github_activity",
                    arguments={"limit": 5},
                    result_summary=summary,
                    timestamp_iso=self._now_iso(),
                )
            )

        # 4. File GitHub advisory (only when explicitly requested)
        if any(kw in q_lower for kw in ("file advisory", "file a github advisory", "post advisory", "open advisory")):
            res = self.file_github_advisory()
            summary = f"Filed GitHub advisory: {res.get('advisory_url') or 'created'}"
            executions.append(
                ToolExecution(
                    tool_name="file_github_advisory",
                    arguments={"title": None},
                    result_summary=summary,
                    timestamp_iso=self._now_iso(),
                )
            )

        # 5. Bunker checkpoint / snapshot
        if any(kw in q_lower for kw in ("checkpoint", "snapshot", "save bunker", "bunker save")):
            reason = f"Bunker Radio: {question.strip()[:80]}"
            res = self.create_bunker_checkpoint(reason=reason)
            summary = (
                f"Created checkpoint {res.get('checkpoint_id', 'unknown')} "
                f"(risk={res.get('risk_level', 'LOW')} {res.get('max_risk_score', 0):.0f}/100, "
                f"source={res.get('source', 'local_sim')})"
            )
            executions.append(
                ToolExecution(
                    tool_name="create_bunker_checkpoint",
                    arguments={"reason": reason},
                    result_summary=summary,
                    timestamp_iso=self._now_iso(),
                )
            )

        # 6. Synoptic tensor / high-altitude / Chinook / boiling point query
        if any(
            kw in q_lower
            for kw in (
                "synoptic",
                "radar",
                "tensor",
                "chinook",
                "gradient",
                "advection",
                "divergence",
                "cavitation",
                "boil",
                "rockies",
                "denver",
                "altitude",
                "elevation",
                "mountain",
            )
        ):
            target_guess = "denver"
            if "chicago" in q_lower:
                target_guess = "chicago"
            elif "boston" in q_lower:
                target_guess = "boston"
            try:
                res = self.synoptic_analysis(target=target_guess)
                summary = (
                    f"{res['center_name']} (alt {res['elevation_m']:.0f}m): "
                    f"grad={res['pressure_gradient_hpa_per_100km']:.2f} hPa/100km, "
                    f"adv={res['thermal_advection_c_per_hr']:+.2f}°C/hr, "
                    f"div={res['wind_divergence_1e5_per_s']:+.2f}e-5/s, "
                    f"boils at {res['boiling_point_c']:.1f}°C, "
                    f"cavitation={res['cavitation_boilover_index']:.1f}/100, "
                    f"chinook={res['chinook_index']:.0f}/100."
                )
                executions.append(
                    ToolExecution(
                        tool_name="synoptic_analysis",
                        arguments={"target": target_guess},
                        result_summary=summary,
                        timestamp_iso=self._now_iso(),
                    )
                )
            except Exception as exc:
                logger.warning("Tool synoptic_analysis failed: {}", exc)

        # 7. Planetary anomaly search (deepest low, strongest wind, jetstream, thermal advection)
        if any(
            kw in q_lower
            for kw in (
                "anomaly",
                "deepest low",
                "lowest pressure",
                "strongest wind",
                "jetstream",
                "polar jet",
                "cyclone",
                "trough",
            )
        ):
            criterion = "deepest_low"
            if any(k in q_lower for k in ("wind", "jet", "speed", "gale")):
                criterion = "strongest_wind"
            elif any(k in q_lower for k in ("thermal", "chinook", "heat", "front")):
                criterion = "thermal_gradient"
            res = self.find_atmospheric_anomaly(criterion=criterion)
            summary = (
                f"Global anomaly: {res.get('name')} at ({res.get('lat', 0):.2f}°, {res.get('lon', 0):.2f}°). "
                f"Significance: {res.get('metadata', {}).get('significance', 'Planetary extreme')}"
            )
            executions.append(
                ToolExecution(
                    tool_name="find_atmospheric_anomaly",
                    arguments={"criterion": criterion},
                    result_summary=summary,
                    timestamp_iso=self._now_iso(),
                )
            )

        # 8. Publication PDF Research Dossier generation
        if any(
            kw in q_lower
            for kw in (
                "dossier",
                "pdf",
                "research report",
                "download report",
                "compile report",
                "full report",
            )
        ):
            target_guess = "denver"
            for candidate in ("everest", "tokyo", "geneva", "reykjavik", "patagonia", "chicago", "boston"):
                if candidate in q_lower:
                    target_guess = candidate
                    break
            try:
                res = self.generate_research_dossier(target=target_guess)
                summary = (
                    f"Compiled 2-page PDF dossier for {res.get('target')} "
                    f"({res.get('pdf_size_bytes', 0)} bytes). Download: {res.get('download_url')}"
                )
                executions.append(
                    ToolExecution(
                        tool_name="generate_research_dossier",
                        arguments={"target": target_guess},
                        result_summary=summary,
                        timestamp_iso=self._now_iso(),
                    )
                )
            except Exception as exc:
                logger.warning("Tool generate_research_dossier failed: {}", exc)

        # 9. Geocoding / Any-Location Pinpointing
        is_anomaly_present = any(e.tool_name == "find_atmospheric_anomaly" for e in executions)
        meta_research_phrases = (
            "what to research",
            "what should i research",
            "where on earth should",
            "where on earth can",
            "help me pinpoint",
            "pinpoint what",
            "where to research",
            "pinpoint where on earth",
        )
        is_meta_research = any(phrase in q_lower for phrase in meta_research_phrases)

        if is_meta_research and not is_anomaly_present:
            res_anom = self.find_atmospheric_anomaly(criterion="deepest_low")
            summary = (
                f"Planetary Research Guidance: Recommended priority focus on {res_anom.get('name')} "
                f"({res_anom.get('lat', 0):.2f}°, {res_anom.get('lon', 0):.2f}°). "
                f"Significance: {res_anom.get('metadata', {}).get('significance', 'Active planetary research target')}. "
                "Alternative global hotspots: Roaring Forties Polar Jet, Mount Everest Summit Sounding, Denver Front Range Chinook Ridge."
            )
            executions.append(
                ToolExecution(
                    tool_name="find_atmospheric_anomaly",
                    arguments={"criterion": "deepest_low"},
                    result_summary=summary,
                    timestamp_iso=self._now_iso(),
                )
            )
        elif (
            any(
                kw in q_lower
                for kw in (
                    "geocode",
                    "pinpoint",
                    "research",
                    "where is",
                    "find",
                    "locate",
                    "everest",
                    "tokyo",
                    "geneva",
                    "reykjavik",
                    "patagonia",
                    "matterhorn",
                    "himalayas",
                    "alps",
                    "antarctica",
                )
            )
            and not is_anomaly_present
            and not any(e.tool_name == "scan_location" for e in executions)
        ):
            # Extract target
            target_query = question
            for prefix in ("geocode", "pinpoint", "where is", "research", "find", "locate"):
                if prefix in q_lower:
                    parts = q_lower.split(prefix, 1)
                    if len(parts) > 1 and parts[1].strip():
                        target_query = parts[1].strip().strip("?.,!")
                        break
            # Avoid geocoding non-geographic question fragments
            if target_query.lower() not in (
                "the deepest low",
                "the deepest low right now",
                "strongest wind",
                "anomalies",
                "atmospheric anomalies",
            ):
                try:
                    res = self.geocode_location(query=target_query)
                    summary = (
                        f"Geocoded {res.get('name')}: ({res.get('lat', 0):.4f}°, {res.get('lon', 0):.4f}°) "
                        f"at {res.get('elevation_m', 0):.0f}m ({res.get('source')})"
                    )
                    executions.append(
                        ToolExecution(
                            tool_name="geocode_location",
                            arguments={"query": target_query},
                            result_summary=summary,
                            timestamp_iso=self._now_iso(),
                        )
                    )
                except Exception as exc:
                    logger.warning("Tool geocode_location failed: {}", exc)

        # Default fallback: always provide ranked location comparison for grounded telemetry
        if not executions:
            res = self.compare_locations()
            safest = res.get("safest")
            summary = (
                f"Watchlist overview ({res.get('count', 0)} cities): "
                f"safest is {safest['location']} (fryer={safest['deep_fryer_hazard']}, "
                f"risk={safest['risk_score']:.0f}/100)."
                if safest
                else "No watchlist locations available."
            )
            executions.append(
                ToolExecution(
                    tool_name="compare_locations",
                    arguments={},
                    result_summary=summary,
                    timestamp_iso=self._now_iso(),
                )
            )

        logger.info(
            "ToolRegistry routed {} tool(s) for question: {}",
            len(executions),
            [e.tool_name for e in executions],
        )
        return executions
