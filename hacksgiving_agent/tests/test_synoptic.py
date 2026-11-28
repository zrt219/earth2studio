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

from datetime import datetime
from pathlib import Path

import numpy as np
import pytest
import xarray as xr

from hacksgiving_agent import synoptic
from hacksgiving_agent.synoptic import (
    SynopticGrid,
    compute_high_altitude_cavitation_index,
    compute_pressure_gradient,
    compute_thermal_advection,
    compute_wind_divergence,
    fetch_synoptic_tensor,
)


def test_synoptic_grid_dataclass_and_dict() -> None:
    grid = SynopticGrid(
        center_name="Denver Front Range (Rockies)",
        center_lat=39.7392,
        center_lon=-104.9903,
        lats=[41.0 - i * 0.25 for i in range(11)],
        lons=[-106.25 + j * 0.25 for j in range(11)],
        msl_grid=[[1013.25] * 11 for _ in range(11)],
        temp_grid=[[15.0] * 11 for _ in range(11)],
        u_grid=[[5.0] * 11 for _ in range(11)],
        v_grid=[[0.0] * 11 for _ in range(11)],
        wind_speed_grid=[[5.0] * 11 for _ in range(11)],
        pressure_gradient_hpa_per_100km=1.2,
        wind_divergence_1e5_per_s=0.5,
        thermal_advection_c_per_hr=0.0,
        cavitation_boilover_index=35.0,
        elevation_m=1609.0,
        provenance_cycle="MOCK-CYCLE",
    )
    d = grid.to_dict()
    assert d["center_name"] == "Denver Front Range (Rockies)"
    assert d["elevation_m"] == 1609.0
    assert len(d["msl_grid"]) == 11
    assert len(d["msl_grid"][0]) == 11
    assert d["provenance_cycle"] == "MOCK-CYCLE"


def test_compute_pressure_gradient_flat_and_linear() -> None:
    flat = [[1013.25] * 11 for _ in range(11)]
    assert compute_pressure_gradient(flat, dx_km=20.0, dy_km=25.0) == 0.0

    # Linear gradient: pressure drops by 1 hPa per 20 km along X
    # dP/dx = 1/20 hPa/km = 5 hPa / 100 km
    linear_x = [[1000.0 + j * 1.0 for j in range(11)] for _ in range(11)]
    grad_x = compute_pressure_gradient(linear_x, dx_km=20.0, dy_km=25.0)
    assert grad_x == pytest.approx(5.0, abs=0.05)


def test_compute_wind_divergence() -> None:
    zero_u = [[0.0] * 11 for _ in range(11)]
    zero_v = [[0.0] * 11 for _ in range(11)]
    assert compute_wind_divergence(zero_u, zero_v, dx_m=20000.0, dy_m=25000.0) == 0.0

    # Divergent wind: u grows with x (+1 m/s per 100 km = 1e-5 s^-1)
    div_u = [[float(j) for j in range(11)] for _ in range(11)]
    # du/dx = 1.0 / 100,000 m = 1e-5 s^-1 -> wind_divergence_1e5_per_s = 1.0
    div_val = compute_wind_divergence(div_u, zero_v, dx_m=100000.0, dy_m=100000.0)
    assert div_val == pytest.approx(1.0, abs=0.05)


def test_compute_thermal_advection() -> None:
    zero_wind = [[0.0] * 11 for _ in range(11)]
    uniform_temp = [[10.0] * 11 for _ in range(11)]
    assert (
        compute_thermal_advection(
            zero_wind, zero_wind, uniform_temp, dx_m=20000.0, dy_m=25000.0
        )
        == 0.0
    )

    # Warm air advection: temperature increases to the West (decreasing j)
    # Cold air to the East (increasing j): dT/dx = -2 C per 100 km = -2e-5 C/m
    # Westerly wind blowing East (u = +10 m/s):
    # Advection = - u * dT/dx = - 10 * (-2e-5) = +2e-4 C/s = +0.72 C/hr
    temp_grid = [[20.0 - j * 2.0 for j in range(11)] for _ in range(11)]
    u_grid = [[10.0] * 11 for _ in range(11)]
    adv = compute_thermal_advection(
        u_grid, zero_wind, temp_grid, dx_m=100000.0, dy_m=100000.0
    )
    assert adv == pytest.approx(0.72, abs=0.05)


def test_compute_high_altitude_cavitation_index() -> None:
    # Calm sea-level baseline
    calm_sea = compute_high_altitude_cavitation_index(
        elevation_m=0.0,
        temp_c=18.0,
        wind_mps=2.0,
        pressure_delta_hpa=0.5,
    )
    assert calm_sea == 0.0

    # Denver (1609m) under severe Front Range lee-cyclogenesis:
    # 1609m altitude + -7.5 hPa drop + 16 m/s downslope wind + -6C cold
    denver_severe = compute_high_altitude_cavitation_index(
        elevation_m=1609.0,
        temp_c=-6.0,
        wind_mps=16.0,
        pressure_delta_hpa=-7.5,
    )
    # Expect baseline alt (~24 pts) + drop (~31 pts) + wind (~21 pts) + temp (~2 pts) ~ 78 pts
    assert 65.0 <= denver_severe <= 90.0


def test_fetch_synoptic_tensor_mock_denver() -> None:
    grid = fetch_synoptic_tensor(
        lat=39.7392,
        lon=-104.9903,
        location_name="Denver Front Range (Rockies)",
        elevation_m=1609.0,
        mock=True,
    )
    assert isinstance(grid, SynopticGrid)
    assert grid.center_name == "Denver Front Range (Rockies)"
    assert grid.elevation_m == 1609.0
    assert len(grid.lats) == 11
    assert len(grid.lons) == 11
    assert len(grid.msl_grid) == 11
    assert len(grid.msl_grid[0]) == 11
    assert len(grid.temp_grid) == 11
    assert len(grid.temp_grid[0]) == 11
    assert len(grid.u_grid) == 11
    assert len(grid.v_grid) == 11
    assert len(grid.wind_speed_grid) == 11

    # Grid centers should match target coordinates
    assert grid.center_lat == pytest.approx(39.7392, abs=0.001)
    assert grid.center_lon == pytest.approx(-104.9903, abs=0.001)
    assert grid.lats[5] == pytest.approx(39.7392, abs=0.001)
    assert grid.lons[5] == pytest.approx(-104.9903, abs=0.001)

    # Physical checks on Front Range lee cyclogenesis
    assert 985.0 <= grid.msl_grid[5][5] <= 1015.0
    assert grid.pressure_gradient_hpa_per_100km > 0.0
    assert grid.cavitation_boilover_index > 30.0
    assert "MOCK-GFS-LEE-CYCLO" in grid.provenance_cycle


def test_fetch_synoptic_tensor_live_with_fake_gfs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lats = np.linspace(42.0, 37.0, 21)
    lons = np.linspace(250.0, 260.0, 41)  # 0..360 longitude coordinates
    variables = ["t2m", "u10m", "v10m", "msl"]

    data = np.zeros((1, len(variables), len(lats), len(lons)), dtype=np.float64)
    data[0, variables.index("t2m"), :, :] = 271.15  # -2.0 C
    data[0, variables.index("u10m"), :, :] = 8.5
    data[0, variables.index("v10m"), :, :] = -4.0
    data[0, variables.index("msl"), :, :] = 100800.0  # 1008.0 hPa

    fake_da = xr.DataArray(
        data=data,
        dims=["time", "variable", "lat", "lon"],
        coords={
            "time": [datetime(2026, 11, 24, 0, 0)],
            "variable": variables,
            "lat": lats,
            "lon": lons,
        },
    )

    class FakeGFS:
        def __init__(self, **kwargs: object) -> None:
            pass

        def __call__(
            self,
            time: list[datetime],
            variables: list[str],
        ) -> xr.DataArray:
            return fake_da

    monkeypatch.setattr(synoptic, "GFS", FakeGFS)

    grid = fetch_synoptic_tensor(
        lat=39.7392,
        lon=-104.9903,
        location_name="Denver Front Range (Rockies)",
        elevation_m=1609.0,
        mock=False,
    )
    assert grid.center_name == "Denver Front Range (Rockies)"
    assert len(grid.msl_grid) == 11
    assert len(grid.msl_grid[0]) == 11
    assert grid.msl_grid[5][5] == pytest.approx(1008.0, abs=0.1)
    assert grid.temp_grid[5][5] == pytest.approx(-2.0, abs=0.1)
    assert grid.wind_speed_grid[5][5] == pytest.approx(np.hypot(8.5, -4.0), abs=0.1)
    assert "NOAA-GFS-AWS" in grid.provenance_cycle


def test_fetch_synoptic_tensor_handles_gfs_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FailingGFS:
        def __init__(self, **kwargs: object) -> None:
            pass

        def __call__(self, *args: object, **kwargs: object) -> xr.DataArray:
            raise ConnectionError("AWS S3 index unreachable")

    monkeypatch.setattr(synoptic, "GFS", FailingGFS)
    with pytest.raises(RuntimeError, match="Failed to fetch live GFS synoptic tensor"):
        fetch_synoptic_tensor(
            lat=39.7392,
            lon=-104.9903,
            location_name="Denver",
            mock=False,
        )


def test_synoptic_module_conventions() -> None:
    src = Path(synoptic.__file__).read_text(encoding="utf-8")
    assert "SPDX-License-Identifier: Apache-2.0" in src
    assert "print(" not in src


def test_compute_chinook_index() -> None:
    # Low elevations (<500m) are not lee mountain environments
    assert synoptic.compute_chinook_index(u_mps=15.0, v_mps=0.0, elevation_m=100.0, pressure_gradient_hpa_per_100km=4.0) == 0.0

    # Denver elevation (1609m) with cross-barrier westerly flow (u=14 m/s) and tight gradient (3.5 hPa/100km)
    idx = synoptic.compute_chinook_index(u_mps=14.0, v_mps=-2.0, elevation_m=1609.0, pressure_gradient_hpa_per_100km=3.5, temp_c=5.0)
    assert 50.0 <= idx <= 100.0

    # Easterly flow (u <= 0, e.g. upslope blizzard) yields 0.0 even with severe pressure gradient
    idx_upslope = synoptic.compute_chinook_index(u_mps=-12.0, v_mps=-4.0, elevation_m=1609.0, pressure_gradient_hpa_per_100km=6.0)
    assert idx_upslope == 0.0

    # Calm winds at high altitude yield 0.0
    idx_calm = synoptic.compute_chinook_index(u_mps=0.0, v_mps=0.0, elevation_m=1609.0, pressure_gradient_hpa_per_100km=3.0)
    assert idx_calm == 0.0


def test_fetch_synoptic_tensor_in_memory_cache() -> None:
    synoptic.clear_synoptic_cache()
    grid1 = synoptic.fetch_synoptic_tensor(39.7392, -104.9903, mock=True)
    grid2 = synoptic.fetch_synoptic_tensor(39.7392, -104.9903, mock=True)
    assert grid1 is grid2  # Exact cached object returned

    synoptic.clear_synoptic_cache()
    grid3 = synoptic.fetch_synoptic_tensor(39.7392, -104.9903, mock=True)
    assert grid3 is not grid1  # Fresh object after cache clear
    assert grid3.center_name == grid1.center_name


def test_synoptic_coordinate_clamping() -> None:
    # Near North Pole (89.5 N): without clamping, lats would exceed 90.0 N
    grid_pole = synoptic.fetch_synoptic_tensor(89.5, -105.0, mock=True)
    assert all(-90.0 <= lt <= 90.0 for lt in grid_pole.lats)
    assert max(grid_pole.lats) <= 90.0

    # Near South Pole (-89.5 S)
    grid_spole = synoptic.fetch_synoptic_tensor(-89.5, -105.0, mock=True)
    assert all(-90.0 <= lt <= 90.0 for lt in grid_spole.lats)
    assert min(grid_spole.lats) >= -90.0


def test_synoptic_svg_rendering_and_accessibility() -> None:
    from hacksgiving_agent.synoptic_map import render_synoptic_svg

    grid = synoptic.fetch_synoptic_tensor(39.7392, -104.9903, mock=True)
    assert hasattr(grid, "chinook_index")
    assert hasattr(grid, "boiling_point_c")
    assert 92.0 <= grid.boiling_point_c <= 96.0

    svg = render_synoptic_svg(grid)
    assert svg.startswith("<svg")
    assert "<title>" in svg
    assert "<desc>" in svg
    assert "SCALE:" in svg
    assert "Boils:" in svg
    assert "EARTH2STUDIO SYNOPTIC TENSOR RADAR" in svg
    # Ensure header font size is scaled to prevent badge collision
    assert 'font-size="13"' in svg
