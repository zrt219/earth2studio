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

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pytest
import xarray as xr

from hacksgiving_agent import atmos
from hacksgiving_agent.atmos import (
    DEFAULT_TARGETS,
    AtmosReport,
    AtmosSnapshot,
    LocationTarget,
    MockAtmosSource,
    compute_bomb_cyclone_watch,
    compute_deep_fryer_hazard,
    compute_risk_score,
    compute_surface_pressure_hypsometric,
    compute_wind_chill_c,
    fetch_location_weather,
)


def test_compute_wind_chill_c_applies_when_cold_and_windy() -> None:
    chill = compute_wind_chill_c(temp_c=-5.0, wind_mps=10.0)
    assert chill < -5.0
    assert chill == pytest.approx(-13.68, abs=0.05)


def test_compute_wind_chill_c_noop_when_warm_or_calm() -> None:
    assert compute_wind_chill_c(temp_c=18.5, wind_mps=12.0) == 18.5
    assert compute_wind_chill_c(temp_c=-2.0, wind_mps=1.0) == -2.0


@pytest.mark.parametrize(
    "temp_c, feels_like_c, wind_mps, msl_hpa, pressure_delta_hpa, precip_mm, expected_level",
    [
        (16.0, 16.0, 3.0, 1018.0, 0.5, 0.0, "LOW"),
        (4.0, 0.0, 12.0, 1002.0, -3.0, 4.0, "ELEVATED"),
        (2.0, -2.0, 14.0, 996.0, -4.5, 8.0, "SEVERE"),
        (-15.0, -28.0, 26.0, 968.0, -12.0, 25.0, "BUNKER"),
    ],
)
def test_compute_risk_score_levels(
    temp_c: float,
    feels_like_c: float,
    wind_mps: float,
    msl_hpa: float,
    pressure_delta_hpa: float,
    precip_mm: float,
    expected_level: str,
) -> None:
    score, level = compute_risk_score(
        temp_c=temp_c,
        feels_like_c=feels_like_c,
        wind_mps=wind_mps,
        msl_hpa=msl_hpa,
        pressure_delta_hpa=pressure_delta_hpa,
        precip_mm=precip_mm,
    )
    assert 0.0 <= score <= 100.0
    assert level == expected_level


def test_fetch_location_weather_mock_is_deterministic() -> None:
    targets = [
        LocationTarget(name="Anchorage", lat=61.2181, lon=-149.9003, purpose="outpost"),
        LocationTarget(name="New Orleans", lat=29.9511, lon=-90.0715, purpose="port"),
        LocationTarget(name="Denver", lat=39.7392, lon=-104.9903),
    ]
    report_a = fetch_location_weather(targets, mock=True)
    report_b = fetch_location_weather(targets, mock=True)

    assert isinstance(report_a, AtmosReport)
    assert report_a.source_name == "MockAtmosSource"
    assert len(report_a.snapshots) == 3
    assert report_a.snapshots == report_b.snapshots
    assert report_a.max_risk_score == max(s.risk_score for s in report_a.snapshots)
    for snap in report_a.snapshots:
        assert isinstance(snap, AtmosSnapshot)
        assert snap.risk_level in {"LOW", "ELEVATED", "SEVERE", "BUNKER"}
        assert snap.location.name in snap.omen
        assert 0.0 <= snap.risk_score <= 100.0


def test_mock_atmos_source_timestamp_is_utc_iso() -> None:
    src = MockAtmosSource()
    parsed = datetime.fromisoformat(src.timestamp_iso)
    assert parsed.tzinfo is not None


def _build_synthetic_gfs_fx_array(cycle_time: datetime) -> xr.DataArray:
    lats = np.array([61.25, 39.75, 30.0])
    lons = np.array([210.0, 255.0, 270.0])  # 0..360 deg (Anchorage, Denver, NOLA)
    variables = ["t2m", "u10m", "v10m", "msl", "tp"]
    lead_times = [timedelta(hours=0), timedelta(hours=6)]

    data = np.zeros((1, 2, len(variables), len(lats), len(lons)), dtype=np.float64)
    # Lead time 0h
    data[0, 0, variables.index("msl"), :, :] = 101200.0
    data[0, 0, variables.index("tp"), :, :] = np.nan  # tp absent at f000

    # Lead time 6h: Anchorage cold/stormy, Denver calm, NOLA rainy
    data[0, 1, variables.index("t2m"), 0, 0] = 268.15  # -5.0 C
    data[0, 1, variables.index("u10m"), 0, 0] = 12.0
    data[0, 1, variables.index("v10m"), 0, 0] = 16.0  # 20.0 m/s
    data[0, 1, variables.index("msl"), 0, 0] = 99800.0  # -14.0 hPa delta
    data[0, 1, variables.index("tp"), 0, 0] = 0.015  # 15.0 mm

    data[0, 1, variables.index("t2m"), 1, 1] = 288.15  # +15.0 C
    data[0, 1, variables.index("u10m"), 1, 1] = 2.0
    data[0, 1, variables.index("v10m"), 1, 1] = 0.0
    data[0, 1, variables.index("msl"), 1, 1] = 101400.0  # +2.0 hPa delta
    data[0, 1, variables.index("tp"), 1, 1] = 0.0

    return xr.DataArray(
        data=data,
        dims=["time", "lead_time", "variable", "lat", "lon"],
        coords={
            "time": [cycle_time],
            "lead_time": lead_times,
            "variable": variables,
            "lat": lats,
            "lon": lons,
        },
    )


def test_fetch_location_weather_gfs_fx_nearest_gridpoint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}

    class FakeGFSFX:
        def __init__(self, source: str = "aws", cache: bool = True, verbose: bool = False) -> None:
            captured["init"] = (source, cache, verbose)

        def __call__(
            self,
            time: list[datetime],
            lead_time: list[timedelta],
            variable: list[str],
        ) -> xr.DataArray:
            captured["call"] = (time, lead_time, variable)
            return _build_synthetic_gfs_fx_array(time[0])

    monkeypatch.setattr(atmos, "GFS_FX", FakeGFSFX)

    targets = [
        LocationTarget(name="Anchorage", lat=61.2181, lon=-149.9003, purpose="bunker"),
        LocationTarget(name="Denver", lat=39.7392, lon=-104.9903),
    ]
    report = fetch_location_weather(targets, source="gfs", mock=False)

    assert report.source_name == "earth2studio.data.GFS_FX"
    assert len(report.snapshots) == 2

    anch = report.snapshots[0]
    assert anch.temp_c == pytest.approx(-5.0, abs=0.01)
    assert anch.wind_mps == pytest.approx(20.0, abs=0.01)
    assert anch.msl_hpa == pytest.approx(998.0, abs=0.01)
    assert anch.pressure_delta_hpa == pytest.approx(-14.0, abs=0.01)
    assert anch.precip_mm == pytest.approx(15.0, abs=0.01)
    assert anch.feels_like_c < anch.temp_c
    assert anch.risk_level == "BUNKER"

    den = report.snapshots[1]
    assert den.temp_c == pytest.approx(15.0, abs=0.01)
    assert den.pressure_delta_hpa == pytest.approx(2.0, abs=0.01)
    assert den.precip_mm == pytest.approx(0.0, abs=0.01)
    assert den.risk_level == "LOW"


def test_fetch_location_weather_gfs_analysis_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeGFS:
        def __init__(self, source: str = "aws", cache: bool = True, verbose: bool = False) -> None:
            pass

        def __call__(
            self,
            time: list[datetime],
            variable: list[str],
        ) -> xr.DataArray:
            lats = np.array([40.0])
            lons = np.array([-105.0])  # Test negative-lon grid branch
            data = np.zeros((2, len(variable), 1, 1), dtype=np.float64)
            data[0, variable.index("msl"), 0, 0] = 101000.0
            data[1, variable.index("msl"), 0, 0] = 100500.0
            data[1, variable.index("t2m"), 0, 0] = 278.15
            data[1, variable.index("u10m"), 0, 0] = 3.0
            data[1, variable.index("v10m"), 0, 0] = 4.0
            return xr.DataArray(
                data=data,
                dims=["time", "variable", "lat", "lon"],
                coords={"time": time, "variable": variable, "lat": lats, "lon": lons},
            )

    monkeypatch.setattr(atmos, "GFS", FakeGFS)
    report = fetch_location_weather(
        [LocationTarget(name="Boulder", lat=40.015, lon=-105.27)],
        source="gfs_analysis",
        mock=False,
    )
    assert report.source_name == "earth2studio.data.GFS"
    snap = report.snapshots[0]
    assert snap.temp_c == pytest.approx(5.0, abs=0.01)
    assert snap.wind_mps == pytest.approx(5.0, abs=0.01)
    assert snap.pressure_delta_hpa == pytest.approx(-5.0, abs=0.01)
    assert snap.precip_mm == 0.0


def test_fetch_location_weather_raises_clear_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(ValueError, match="At least one LocationTarget"):
        fetch_location_weather([], mock=True)

    with pytest.raises(ValueError, match="Unsupported weather source"):
        fetch_location_weather([LocationTarget("NYC", 40.7, -74.0)], source="mars")

    class FailingGFSFX:
        def __init__(self, **kwargs: object) -> None:
            pass

        def __call__(self, *args: object, **kwargs: object) -> xr.DataArray:
            raise ConnectionError("S3 offline")

    monkeypatch.setattr(atmos, "GFS_FX", FailingGFSFX)
    with pytest.raises(RuntimeError, match="Failed to fetch GFS atmospheric data"):
        fetch_location_weather([LocationTarget("NYC", 40.7, -74.0)], source="gfs", mock=False)


def test_atmos_module_conventions() -> None:
    src = Path(atmos.__file__).read_text(encoding="utf-8")
    assert "SPDX-License-Identifier: Apache-2.0" in src
    assert "print(" not in src


def test_deep_fryer_hazard_and_bomb_cyclone_watch() -> None:
    assert compute_deep_fryer_hazard(wind_mps=3.0, precip_mm=0.0) == "SAFE"
    assert compute_deep_fryer_hazard(wind_mps=8.5, precip_mm=0.0) == "CAUTION"
    assert compute_deep_fryer_hazard(wind_mps=13.0, precip_mm=0.0) == "ABORT"
    assert compute_deep_fryer_hazard(wind_mps=2.0, precip_mm=12.0) == "ABORT"

    assert compute_bomb_cyclone_watch(-6.5, [1012.0, 1005.5]) is True
    assert compute_bomb_cyclone_watch(-3.0, [1016.0, 1013.0, 1008.0, 1003.0]) is True
    assert compute_bomb_cyclone_watch(-2.0, [1015.0, 1013.0, 1012.0]) is False


def test_mock_atmos_produces_5_point_pressure_series() -> None:
    report = fetch_location_weather(
        [LocationTarget(name="Chicago", lat=41.88, lon=-87.63, purpose="infra")],
        mock=True,
    )
    snap = report.snapshots[0]
    assert len(snap.pressure_series_hpa) == 5
    assert snap.deep_fryer_hazard in {"SAFE", "CAUTION", "ABORT"}
    assert isinstance(snap.bomb_cyclone_watch, bool)


def test_bomb_cyclone_watch_detects_mid_series_peak_to_trough_drawdown() -> None:
    """Rapid >=12 hPa drop after an initial pressure ridge triggers Bomb Cyclone Watch."""
    # Starts at 1000, rises to 1012, then crashes 14 hPa to 998 (all 6h steps < 6 hPa)
    assert compute_bomb_cyclone_watch(-4.0, [1000.0, 1012.0, 1007.0, 1002.0, 998.0]) is True
    # Steady rise has zero drawdown
    assert compute_bomb_cyclone_watch(2.0, [1000.0, 1004.0, 1008.0, 1012.0, 1016.0]) is False


def test_default_targets_and_elevation() -> None:
    assert len(DEFAULT_TARGETS) >= 3
    denver = DEFAULT_TARGETS[0]
    assert denver.name == "Denver Front Range (Rockies)"
    assert denver.elevation_m == 1609.0
    assert pytest.approx(denver.lat, abs=0.01) == 39.74
    assert pytest.approx(denver.lon, abs=0.01) == -104.99

    chicago = DEFAULT_TARGETS[1]
    assert "Chicago" in chicago.name
    assert chicago.elevation_m == 204.0

    boston = DEFAULT_TARGETS[2]
    assert "Boston" in boston.name
    assert boston.elevation_m == 6.0


def test_compute_surface_pressure_hypsometric() -> None:
    # At sea level (elevation=0), P_sfc == P_msl
    assert compute_surface_pressure_hypsometric(1013.25, 0.0, 15.0) == 1013.25

    # At Denver (1609m) and standard temp (15 C = 288.15 K):
    # P_sfc = 1013.25 * exp(-9.80665 * 1609 / (287.05 * 288.15)) ~ 837.2 hPa
    p_denver = compute_surface_pressure_hypsometric(1013.25, 1609.0, 15.0)
    assert 830.0 < p_denver < 845.0
    assert p_denver == pytest.approx(837.21, abs=0.1)

    # Snapshot populated with surface pressure
    report = fetch_location_weather(
        [LocationTarget("Denver", 39.7392, -104.9903, elevation_m=1609.0)],
        mock=True,
    )
    snap = report.snapshots[0]
    assert snap.surface_pressure_hpa < snap.msl_hpa
    assert snap.surface_pressure_hpa == pytest.approx(
        compute_surface_pressure_hypsometric(snap.msl_hpa, 1609.0, snap.temp_c),
        abs=0.01,
    )
    assert 92.0 <= snap.boiling_point_c <= 96.0


def test_compute_boiling_point_c_antoine() -> None:
    # Standard sea level pressure boiling point is 100.0 C
    t_sea = atmos.compute_boiling_point_c(1013.25)
    assert t_sea == pytest.approx(100.0, abs=0.2)

    # Denver ~840 hPa boils around ~94.9 C
    t_denver = atmos.compute_boiling_point_c(840.0)
    assert 94.0 < t_denver < 96.0
    assert t_denver == pytest.approx(94.9, abs=0.3)

    # Eisenhower Tunnel / 3000m ~700 hPa boils around ~90 C
    t_pass = atmos.compute_boiling_point_c(700.0)
    assert 89.0 < t_pass < 91.0

    # Negative elevation (Death Valley -86m, ~1023 hPa)
    p_death_valley = compute_surface_pressure_hypsometric(1013.25, -86.0, 25.0)
    assert p_death_valley > 1013.25
    t_dv = atmos.compute_boiling_point_c(p_death_valley)
    assert t_dv >= 100.0

    # Dead Sea (-430m, ~1066 hPa)
    p_dead_sea = compute_surface_pressure_hypsometric(1013.25, -430.0, 30.0)
    assert p_dead_sea > 1060.0
    t_dead_sea = atmos.compute_boiling_point_c(p_dead_sea)
    assert 101.0 <= t_dead_sea <= 102.5

    # Mount Everest (8,848m, ~314 hPa, -20C)
    p_everest = compute_surface_pressure_hypsometric(1013.25, 8848.0, -20.0)
    assert 300.0 < p_everest < 340.0
    t_everest = atmos.compute_boiling_point_c(p_everest)
    assert 69.0 <= t_everest <= 72.0

    # Extreme clamping: near vacuum (50 hPa) clamped to 100 hPa (~45.8 C)
    assert atmos.compute_boiling_point_c(50.0) == pytest.approx(45.8, abs=0.5)
    # High pressure (2000 hPa) clamped to 1500 hPa (~111.4 C)
    assert atmos.compute_boiling_point_c(2000.0) == pytest.approx(111.4, abs=0.5)

