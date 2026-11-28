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

"""CPU-friendly Earth2Studio atmospheric data and risk engine for Barometric Uncle."""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

import numpy as np
import xarray as xr
from loguru import logger

try:
    from earth2studio.data import GFS, GFS_FX
except Exception:  # noqa: BLE001
    GFS: Any = None  # type: ignore[no-redef]
    GFS_FX: Any = None  # type: ignore[no-redef]

RiskLevel = Literal["LOW", "ELEVATED", "SEVERE", "BUNKER"]

GFS_VARIABLES: list[str] = ["t2m", "u10m", "v10m", "msl", "tp"]


@dataclass(frozen=True)
class LocationTarget:
    """Target geographic location for atmospheric monitoring."""

    name: str
    lat: float
    lon: float
    purpose: str = "general"
    elevation_m: float = 0.0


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


@dataclass(frozen=True)
class AtmosSnapshot:
    """Processed atmospheric conditions and Barometric Uncle risk assessment."""

    location: LocationTarget
    timestamp_iso: str
    temp_c: float
    feels_like_c: float
    wind_mps: float
    msl_hpa: float
    pressure_delta_hpa: float
    precip_mm: float
    risk_score: float
    risk_level: str
    omen: str
    pressure_series_hpa: list[float] = field(default_factory=list)
    bomb_cyclone_watch: bool = False
    deep_fryer_hazard: str = "SAFE"
    surface_pressure_hpa: float = 0.0
    boiling_point_c: float = 100.0


@dataclass(frozen=True)
class AtmosReport:
    """Aggregated atmospheric report across one or more target locations."""

    generated_at_iso: str
    source_name: str
    snapshots: list[AtmosSnapshot]
    max_risk_score: float
    summary: str


def compute_wind_chill_c(temp_c: float, wind_mps: float) -> float:
    """Compute wind chill / feels-like temperature in Celsius.

    Uses the standard North American / Environment Canada wind chill index when
    ``temp_c <= 10.0`` and ``wind_mps * 3.6 > 4.8``. Otherwise returns ``temp_c``.
    """
    wind_kmh = max(0.0, wind_mps) * 3.6
    if temp_c <= 10.0 and wind_kmh > 4.8:
        wind_pow = wind_kmh**0.16
        chill = 13.12 + 0.6215 * temp_c - 11.37 * wind_pow + 0.3965 * temp_c * wind_pow
        return round(min(temp_c, chill), 2)
    return round(temp_c, 2)


def compute_surface_pressure_hypsometric(
    msl_hpa: float,
    elevation_m: float,
    temp_c: float,
) -> float:
    """Calculate local surface pressure from MSL pressure via the hypsometric equation.

    Uses P_sfc = P_msl * exp(-g * z / (R * T)) where:
    g = 9.80665 m/s^2, R = 287.05 J/(kg*K), and T = max(180.0, temp_c + 273.15).
    For negative elevations (e.g. Death Valley at -86m), barometric pressure increases.
    """
    if elevation_m == 0.0:
        return round(msl_hpa, 2)
    t_k = max(180.0, temp_c + 273.15)
    g = 9.80665
    r_gas = 287.05
    p_sfc = msl_hpa * math.exp(-(g * elevation_m) / (r_gas * t_k))
    return round(p_sfc, 2)


def compute_boiling_point_c(pressure_hpa: float) -> float:
    """Compute the boiling point of water in Celsius at a given atmospheric pressure (hPa).

    Uses the Antoine equation for water:
    log10(P_mmHg) = A - B / (T + C)
    where A = 8.07131, B = 1730.63, C = 233.426.
    Returns boiling point in Celsius rounded to 1 decimal place.
    """
    p_clamped = max(100.0, min(1500.0, pressure_hpa))
    p_mmhg = p_clamped * 0.750062
    denom = 8.07131 - math.log10(p_mmhg)
    if denom <= 0.0:
        return 100.0
    t_c = (1730.63 / denom) - 233.426
    return round(t_c, 1)


def compute_risk_score(
    *,
    temp_c: float,
    feels_like_c: float,
    wind_mps: float,
    msl_hpa: float,
    pressure_delta_hpa: float,
    precip_mm: float,
) -> tuple[float, RiskLevel]:
    """Compute a 0..100 atmospheric risk score and discrete risk level."""
    pressure_drop_pts = max(0.0, -pressure_delta_hpa) * 4.5
    low_pressure_pts = max(0.0, 1005.0 - msl_hpa) * 0.8
    wind_pts = max(0.0, wind_mps - 5.0) * 2.2
    precip_pts = min(30.0, max(0.0, precip_mm) * 1.2)

    cold_pts = min(25.0, abs(feels_like_c) * 0.8) if feels_like_c < 0.0 else 0.0
    heat_pts = min(25.0, (temp_c - 32.0) * 2.0) if temp_c > 32.0 else 0.0

    raw_score = (
        pressure_drop_pts
        + low_pressure_pts
        + wind_pts
        + precip_pts
        + cold_pts
        + heat_pts
    )
    score = round(max(0.0, min(100.0, raw_score)), 1)

    if score >= 75.0:
        level: RiskLevel = "BUNKER"
    elif score >= 50.0:
        level = "SEVERE"
    elif score >= 25.0:
        level = "ELEVATED"
    else:
        level = "LOW"

    return score, level


def compute_deep_fryer_hazard(wind_mps: float, precip_mm: float) -> str:
    """Classify outdoor turkey deep-fryer safety from wind and precipitation."""
    if wind_mps >= 12.0 or precip_mm >= 10.0:
        return "ABORT"
    if wind_mps >= 7.0 or precip_mm >= 3.0:
        return "CAUTION"
    return "SAFE"


def compute_bomb_cyclone_watch(
    pressure_delta_hpa: float,
    pressure_series_hpa: list[float],
) -> bool:
    """Detect rapid cyclogenesis (>=6 hPa/6h drop or >=12 hPa/24h drawdown)."""
    if pressure_delta_hpa <= -6.0:
        return True
    if len(pressure_series_hpa) >= 2:
        running_peak = pressure_series_hpa[0]
        for pressure in pressure_series_hpa[1:]:
            if pressure > running_peak:
                running_peak = pressure
            elif running_peak - pressure >= 12.0:
                return True
    return False


def generate_weird_uncle_omen(
    *,
    location: LocationTarget,
    feels_like_c: float,
    wind_mps: float,
    pressure_delta_hpa: float,
    precip_mm: float,
    risk_level: str,
) -> str:
    """Generate a deterministic scientific atmospheric diagnosis and research omen."""
    if risk_level == "BUNKER":
        return (
            f"{location.name}: Severe cyclonic barometric plunge ({pressure_delta_hpa:+.1f} hPa/6h) "
            f"with {wind_mps:.1f} m/s kinematic shear—critical tropospheric vorticity alert; "
            "trigger atomic Sprite checkpoint."
        )
    if risk_level == "SEVERE":
        return (
            f"{location.name}: Active frontal cyclogenesis detected ({pressure_delta_hpa:+.1f} hPa "
            f"barometric swing, {precip_mm:.1f} mm rain)—steep mesoscale pressure gradient; "
            "alert observation sector."
        )
    if risk_level == "ELEVATED":
        return (
            f"{location.name}: Boundary layer thermal transition ({feels_like_c:.1f}°C, "
            f"{pressure_delta_hpa:+.1f} hPa/6h pressure tendency)—monitor downstream advection "
            "and thermodynamic lapse rates."
        )
    return (
        f"{location.name}: Stable synoptic equilibrium at {wind_mps:.1f} m/s and "
        f"{pressure_delta_hpa:+.1f} hPa/6h—nominal tropospheric profile; baseline observational state."
    )


class MockAtmosSource:
    """Deterministic offline atmospheric data source for tests and demos."""

    def __init__(self, base_time: datetime | None = None) -> None:
        self._base_time = (
            base_time or datetime(2026, 11, 24, 12, 0, tzinfo=timezone.utc)
        ).replace(tzinfo=timezone.utc)

    def fetch_target(self, target: LocationTarget) -> dict[str, Any]:
        """Return deterministic surface atmospheric fields for a target."""
        key = f"{target.name}|{target.lat:.4f}|{target.lon:.4f}|{target.purpose}"
        digest = hashlib.sha256(key.encode("utf-8")).digest()
        u1 = digest[0] / 255.0
        u2 = digest[1] / 255.0
        u3 = digest[2] / 255.0
        u4 = digest[3] / 255.0

        # Latitude-informed baseline temperature in Celsius
        lat_factor = math.cos(math.radians(max(-85.0, min(85.0, target.lat))))
        temp_c = round(-10.0 + 34.0 * lat_factor + (u1 - 0.5) * 14.0, 2)
        wind_mps = round(1.5 + u2 * 18.5, 2)
        msl_hpa = round(985.0 + u3 * 42.0, 2)
        pressure_delta_hpa = round(-9.0 + u4 * 12.0, 2)
        precip_mm = round(max(0.0, -pressure_delta_hpa * 1.8 + u2 * 6.0 - 2.0), 2)

        p0 = round(msl_hpa - pressure_delta_hpa, 2)
        p6 = msl_hpa
        p12 = round(p6 + pressure_delta_hpa * 0.65, 2)
        p18 = round(p12 + pressure_delta_hpa * 0.35, 2)
        p24 = round(p18 + pressure_delta_hpa * 0.15, 2)

        return {
            "temp_c": temp_c,
            "wind_mps": wind_mps,
            "msl_hpa": msl_hpa,
            "pressure_delta_hpa": pressure_delta_hpa,
            "precip_mm": precip_mm,
            "pressure_series_hpa": [p0, p6, p12, p18, p24],
        }

    @property
    def timestamp_iso(self) -> str:
        """ISO-8601 UTC timestamp for mock snapshots."""
        return self._base_time.isoformat()


def _latest_gfs_cycle(now_utc: datetime | None = None, offset_hours: int = 6) -> datetime:
    """Return a naive UTC datetime aligned to a 6-hour GFS synoptic cycle."""
    ref = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc) - timedelta(
        hours=offset_hours
    )
    aligned_hour = (ref.hour // 6) * 6
    return datetime(ref.year, ref.month, ref.day, aligned_hour, 0, 0)


def _normalize_lon_for_grid(lon: float, da: xr.DataArray) -> float:
    """Normalize longitude to match the DataArray's longitude coordinate convention."""
    lon_coord = da.coords["lon"].values
    if float(np.nanmin(lon_coord)) >= 0.0:
        return lon % 360.0
    wrapped = ((lon + 180.0) % 360.0) - 180.0
    return wrapped


def _extract_scalar(point_da: xr.DataArray, variable: str, default: float = 0.0) -> float:
    """Extract a finite float for ``variable`` from a point-selected DataArray."""
    try:
        val = float(point_da.sel(variable=variable).values)
    except (KeyError, ValueError, TypeError):
        return default
    if math.isnan(val) or math.isinf(val):
        return default
    return val


def _snapshot_from_fields(
    *,
    location: LocationTarget,
    timestamp_iso: str,
    temp_c: float,
    wind_mps: float,
    msl_hpa: float,
    pressure_delta_hpa: float,
    precip_mm: float,
    pressure_series_hpa: list[float] | None = None,
) -> AtmosSnapshot:
    """Build an AtmosSnapshot from normalized physical quantities."""
    feels_like_c = compute_wind_chill_c(temp_c, wind_mps)
    risk_score, risk_level = compute_risk_score(
        temp_c=temp_c,
        feels_like_c=feels_like_c,
        wind_mps=wind_mps,
        msl_hpa=msl_hpa,
        pressure_delta_hpa=pressure_delta_hpa,
        precip_mm=precip_mm,
    )
    series = (
        [round(p, 2) for p in pressure_series_hpa]
        if pressure_series_hpa
        else [round(msl_hpa - pressure_delta_hpa, 2), round(msl_hpa, 2)]
    )
    bomb_watch = compute_bomb_cyclone_watch(pressure_delta_hpa, series)
    fryer_hazard = compute_deep_fryer_hazard(wind_mps, precip_mm)
    surface_p = compute_surface_pressure_hypsometric(
        msl_hpa=msl_hpa,
        elevation_m=location.elevation_m,
        temp_c=temp_c,
    )
    boil_c = compute_boiling_point_c(surface_p)
    omen = generate_weird_uncle_omen(
        location=location,
        feels_like_c=feels_like_c,
        wind_mps=wind_mps,
        pressure_delta_hpa=pressure_delta_hpa,
        precip_mm=precip_mm,
        risk_level=risk_level,
    )
    return AtmosSnapshot(
        location=location,
        timestamp_iso=timestamp_iso,
        temp_c=round(temp_c, 2),
        feels_like_c=feels_like_c,
        wind_mps=round(wind_mps, 2),
        msl_hpa=round(msl_hpa, 2),
        pressure_delta_hpa=round(pressure_delta_hpa, 2),
        precip_mm=round(precip_mm, 2),
        risk_score=risk_score,
        risk_level=risk_level,
        omen=omen,
        pressure_series_hpa=series,
        bomb_cyclone_watch=bomb_watch,
        deep_fryer_hazard=fryer_hazard,
        surface_pressure_hpa=surface_p,
        boiling_point_c=boil_c,
    )


def _fetch_gfs_data_array(source: str) -> tuple[xr.DataArray, datetime, str]:
    """Fetch GFS or GFS_FX DataArray, trying latest available 6h cycle."""
    gfs_cls = GFS
    gfs_fx_cls = GFS_FX
    if source == "gfs_analysis" and gfs_cls is None:
        from earth2studio.data import GFS as _GFS

        gfs_cls = _GFS
    elif source != "gfs_analysis" and gfs_fx_cls is None:
        from earth2studio.data import GFS_FX as _GFS_FX

        gfs_fx_cls = _GFS_FX

    last_exc: Exception | None = None
    for offset_hours in (6, 12):
        cycle_time = _latest_gfs_cycle(offset_hours=offset_hours)
        try:
            if source == "gfs_analysis":
                prev_time = cycle_time - timedelta(hours=6)
                ds = gfs_cls(source="aws", cache=True, verbose=False)
                da = ds([prev_time, cycle_time], ["t2m", "u10m", "v10m", "msl"])
                return da, cycle_time, "earth2studio.data.GFS"

            ds_fx = gfs_fx_cls(source="aws", cache=True, verbose=False)
            da = ds_fx(
                [cycle_time],
                [timedelta(hours=h) for h in (0, 6, 12, 18, 24)],
                GFS_VARIABLES,
            )
            return da, cycle_time, "earth2studio.data.GFS_FX"
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                f"GFS fetch failed for cycle {cycle_time.isoformat()}Z: {exc}"
            )
            last_exc = exc

    raise RuntimeError(
        f"Failed to fetch GFS atmospheric data for source={source!r}: {last_exc}"
    ) from last_exc


def _snapshots_from_gfs_array(
    da: xr.DataArray,
    targets: list[LocationTarget],
    cycle_time: datetime,
) -> list[AtmosSnapshot]:
    """Extract nearest-gridpoint AtmosSnapshots from a GFS/GFS_FX xarray DataArray."""
    snapshots: list[AtmosSnapshot] = []
    has_lead_time = "lead_time" in da.dims and da.sizes.get("lead_time", 0) >= 2
    has_two_times = "time" in da.dims and da.sizes.get("time", 0) >= 2

    for target in targets:
        grid_lon = _normalize_lon_for_grid(target.lon, da)
        point = da.sel(lat=target.lat, lon=grid_lon, method="nearest")

        if has_lead_time:
            t0 = point.isel(time=0, lead_time=0)
            t6 = point.isel(time=0, lead_time=1)
            snap_ts = (cycle_time + timedelta(hours=6)).replace(
                tzinfo=timezone.utc
            ).isoformat()
            n_leads = int(da.sizes.get("lead_time", 0))
            pressure_series = [
                _extract_scalar(point.isel(time=0, lead_time=i), "msl", default=101325.0) / 100.0
                for i in range(n_leads)
            ]
        elif has_two_times:
            t0 = point.isel(time=0)
            t6 = point.isel(time=1)
            snap_ts = cycle_time.replace(tzinfo=timezone.utc).isoformat()
            n_times = int(da.sizes.get("time", 0))
            pressure_series = [
                _extract_scalar(point.isel(time=i), "msl", default=101325.0) / 100.0
                for i in range(n_times)
            ]
        else:
            t0 = point.isel(time=0) if "time" in point.dims else point
            t6 = t0
            snap_ts = cycle_time.replace(tzinfo=timezone.utc).isoformat()
            pressure_series = []

        t2m_k = _extract_scalar(t6, "t2m", default=288.15)
        u10m = _extract_scalar(t6, "u10m", default=0.0)
        v10m = _extract_scalar(t6, "v10m", default=0.0)
        msl_pa_now = _extract_scalar(t6, "msl", default=101325.0)
        msl_pa_prev = _extract_scalar(t0, "msl", default=msl_pa_now)
        tp_m = _extract_scalar(t6, "tp", default=0.0)

        temp_c = t2m_k - 273.15
        wind_mps = math.hypot(u10m, v10m)
        msl_hpa = msl_pa_now / 100.0
        pressure_delta_hpa = (msl_pa_now - msl_pa_prev) / 100.0
        precip_mm = max(0.0, tp_m * 1000.0)

        snapshots.append(
            _snapshot_from_fields(
                location=target,
                timestamp_iso=snap_ts,
                temp_c=temp_c,
                wind_mps=wind_mps,
                msl_hpa=msl_hpa,
                pressure_delta_hpa=pressure_delta_hpa,
                precip_mm=precip_mm,
                pressure_series_hpa=pressure_series,
            )
        )
    return snapshots


def fetch_location_weather(
    targets: list[LocationTarget],
    source: str = "gfs",
    mock: bool = False,
) -> AtmosReport:
    """Fetch atmospheric conditions and compute Barometric Uncle risk for targets.

    Parameters
    ----------
    targets:
        Non-empty list of ``LocationTarget`` coordinates to evaluate.
    source:
        Atmospheric source identifier (``"gfs"``, ``"gfs_fx"``, ``"gfs_analysis"``,
        or ``"mock"``).
    mock:
        When ``True``, uses ``MockAtmosSource`` for fast deterministic offline output.
    """
    if not targets:
        raise ValueError("At least one LocationTarget must be provided.")

    normalized_source = source.strip().lower()
    if not mock and normalized_source not in {"gfs", "gfs_fx", "gfs_analysis", "mock"}:
        raise ValueError(f"Unsupported weather source: {source!r}")

    generated_at_iso = datetime.now(timezone.utc).isoformat()

    if mock or normalized_source == "mock":
        mock_src = MockAtmosSource()
        logger.debug(
            f"Generating deterministic mock atmospheric report for {len(targets)} targets"
        )
        snapshots = [
            _snapshot_from_fields(
                location=target,
                timestamp_iso=mock_src.timestamp_iso,
                **mock_src.fetch_target(target),
            )
            for target in targets
        ]
        source_name = "MockAtmosSource"
    else:
        logger.info(
            f"Fetching live Earth2Studio {normalized_source} data for {len(targets)} targets"
        )
        da, cycle_time, source_name = _fetch_gfs_data_array(normalized_source)
        snapshots = _snapshots_from_gfs_array(da, targets, cycle_time)

    max_snap = max(snapshots, key=lambda s: s.risk_score)
    summary = (
        f"{source_name}: {len(snapshots)} location(s) scanned; "
        f"peak risk {max_snap.risk_score:.1f}/100 ({max_snap.risk_level}) "
        f"at {max_snap.location.name}."
    )
    return AtmosReport(
        generated_at_iso=generated_at_iso,
        source_name=source_name,
        snapshots=snapshots,
        max_risk_score=max_snap.risk_score,
        summary=summary,
    )
