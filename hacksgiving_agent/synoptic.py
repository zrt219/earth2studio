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

"""Deep Earth2Studio synoptic tensor physics engine for Barometric Uncle.

Computes 2D synoptic spatial tensor fields (mean sea level pressure, temperature,
horizontal wind vectors, pressure gradients, wind divergence, thermal advection,
and high-altitude cavitation boilover risk) across 0.25-degree GFS grids.
"""

from __future__ import annotations

import math
import threading
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import numpy as np
import xarray as xr
from loguru import logger

from hacksgiving_agent.atmos import (
    compute_boiling_point_c,
    compute_surface_pressure_hypsometric,
)

try:
    from earth2studio.data import GFS
except Exception:  # noqa: BLE001
    GFS: Any = None  # type: ignore[no-redef]

SYNOPTIC_VARIABLES: list[str] = ["t2m", "u10m", "v10m", "msl"]

_SYNOPTIC_CACHE: dict[tuple[float, float, str, float, bool], tuple[float, SynopticGrid]] = {}
_SYNOPTIC_CACHE_LOCK = threading.Lock()
_CACHE_TTL_SECONDS = 180.0  # 3-minute in-memory cache for synoptic grids


def clear_synoptic_cache() -> None:
    """Clear in-memory synoptic grid cache (primarily for tests)."""
    with _SYNOPTIC_CACHE_LOCK:
        _SYNOPTIC_CACHE.clear()


@dataclass
class SynopticGrid:
    """11x11 2D synoptic spatial grid and atmospheric tensor diagnostics."""

    center_name: str
    center_lat: float
    center_lon: float
    lats: list[float]
    lons: list[float]
    msl_grid: list[list[float]]  # hPa
    temp_grid: list[list[float]]  # Celsius
    u_grid: list[list[float]]  # m/s (zonal, East > 0)
    v_grid: list[list[float]]  # m/s (meridional, North > 0)
    wind_speed_grid: list[list[float]]  # m/s
    pressure_gradient_hpa_per_100km: float
    wind_divergence_1e5_per_s: float
    thermal_advection_c_per_hr: float
    cavitation_boilover_index: float
    elevation_m: float
    provenance_cycle: str
    chinook_index: float = 0.0
    boiling_point_c: float = 100.0
    relative_vorticity_1e5_per_s: float = 0.0
    rossby_wave_index: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        """Convert the synoptic grid to a JSON-serializable dictionary."""
        return asdict(self)


def compute_chinook_index(
    u_mps: float,
    v_mps: float,
    elevation_m: float,
    pressure_gradient_hpa_per_100km: float,
    temp_c: float = 0.0,
) -> float:
    """Compute Colorado Front Range Chinook downslope windstorm index (0..100).

    Chinook events feature strong cross-barrier westerly flow (u > 0) crossing
    the Continental Divide, strong leeward pressure gradients (> 1.5 hPa/100km),
    and adiabatic compression warming downslope into the Front Range plains.
    Downslope winds are physically impossible when flow is easterly (u <= 0).
    """
    if elevation_m < 500.0 or u_mps <= 0.0:
        return 0.0  # Downslope Chinook requires cross-barrier westerly flow (u > 0)

    # Cross-barrier westerly wind component (u > 0)
    westerly_pts = max(0.0, u_mps - 3.5) * 3.8

    # Leeward pressure gradient tightening across the mountain barrier
    grad_pts = max(0.0, pressure_gradient_hpa_per_100km - 1.2) * 11.5

    # Mountain elevation factor
    elev_factor = min(1.8, max(0.8, elevation_m / 1600.0))

    # Adiabatic compression warming component (Chinook warm downslope)
    warming_pts = min(15.0, max(0.0, temp_c) * 0.8) if temp_c > 0.0 else 0.0

    raw = (westerly_pts + grad_pts + warming_pts) * elev_factor
    return float(round(max(0.0, min(100.0, raw)), 1))


def compute_pressure_gradient(
    msl_grid: np.ndarray | list[list[float]],
    dx_km: float = 21.36,
    dy_km: float = 27.78,
) -> float:
    """Compute horizontal pressure gradient magnitude in hPa / 100 km at grid center.

    Parameters
    ----------
    msl_grid:
        2D grid of mean sea level pressure values in hPa.
    dx_km:
        Zonal grid cell spacing in kilometers.
    dy_km:
        Meridional grid cell spacing in kilometers.

    Returns
    -------
    float:
        Horizontal pressure gradient magnitude in hPa per 100 km.
    """
    grid = np.asarray(msl_grid, dtype=float)
    if grid.ndim != 2 or grid.shape[0] < 2 or grid.shape[1] < 2:
        return 0.0

    # Row 0 is North (dy < 0 in index space, but magnitude squared is invariant)
    grad_y, grad_x = np.gradient(grid, dy_km, dx_km)
    mag_per_km = np.hypot(grad_x, grad_y)
    mag_per_100km = mag_per_km * 100.0

    cy, cx = grid.shape[0] // 2, grid.shape[1] // 2
    return float(round(float(mag_per_100km[cy, cx]), 2))


def compute_wind_divergence(
    u_grid: np.ndarray | list[list[float]],
    v_grid: np.ndarray | list[list[float]],
    dx_m: float = 21360.0,
    dy_m: float = 27780.0,
) -> float:
    """Compute horizontal wind divergence in units of 10^-5 s^-1 at grid center.

    Divergence = du/dx + dv/dy.
    When row 0 is North (descending latitude), dv/dy = -dv/d(row).

    Parameters
    ----------
    u_grid:
        2D zonal wind component grid (m/s, East > 0).
    v_grid:
        2D meridional wind component grid (m/s, North > 0).
    dx_m:
        Zonal grid spacing in meters.
    dy_m:
        Meridional grid spacing in meters.

    Returns
    -------
    float:
        Horizontal wind divergence in 10^-5 s^-1.
    """
    u = np.asarray(u_grid, dtype=float)
    v = np.asarray(v_grid, dtype=float)
    if u.ndim != 2 or v.ndim != 2 or u.shape != v.shape or u.shape[0] < 2:
        return 0.0

    _, du_dx = np.gradient(u, dy_m, dx_m)
    dv_drow, _ = np.gradient(v, dy_m, dx_m)
    # Row 0 is North, so increasing row is moving South: dv/dy = -dv/drow
    dv_dy = -dv_drow
    div = du_dx + dv_dy
    div_1e5 = div * 1e5

    cy, cx = u.shape[0] // 2, u.shape[1] // 2
    return float(round(float(div_1e5[cy, cx]), 2))


def compute_thermal_advection(
    u_grid: np.ndarray | list[list[float]],
    v_grid: np.ndarray | list[list[float]],
    temp_grid: np.ndarray | list[list[float]],
    dx_m: float = 21360.0,
    dy_m: float = 27780.0,
) -> float:
    """Compute horizontal thermal advection in °C / hour at grid center.

    Advection = - (u * dT/dx + v * dT/dy).
    Positive value indicates warm air advection (warming);
    Negative value indicates cold air advection (cooling).

    Parameters
    ----------
    u_grid:
        2D zonal wind component grid (m/s).
    v_grid:
        2D meridional wind component grid (m/s).
    temp_grid:
        2D temperature grid in Celsius.
    dx_m:
        Zonal grid spacing in meters.
    dy_m:
        Meridional grid spacing in meters.

    Returns
    -------
    float:
        Thermal advection rate in °C per hour.
    """
    u = np.asarray(u_grid, dtype=float)
    v = np.asarray(v_grid, dtype=float)
    t = np.asarray(temp_grid, dtype=float)
    if (
        u.ndim != 2
        or v.ndim != 2
        or t.ndim != 2
        or u.shape != v.shape
        or u.shape != t.shape
        or u.shape[0] < 2
    ):
        return 0.0

    dT_drow, dT_dx = np.gradient(t, dy_m, dx_m)
    # Row 0 is North, so increasing row is moving South: dT/dy = -dT/drow
    dT_dy = -dT_drow

    adv_per_s = -(u * dT_dx + v * dT_dy)
    adv_per_hr = adv_per_s * 3600.0

    cy, cx = t.shape[0] // 2, t.shape[1] // 2
    return float(round(float(adv_per_hr[cy, cx]), 2))


def compute_relative_vorticity(
    u_grid: np.ndarray | list[list[float]],
    v_grid: np.ndarray | list[list[float]],
    dx_m: float = 21360.0,
    dy_m: float = 27780.0,
) -> float:
    """Compute relative vertical vorticity (zeta = dv/dx - du/dy) in 10^-5 s^-1 at grid center.

    Positive vorticity indicates cyclonic rotation (counterclockwise in NH).
    Negative vorticity indicates anticyclonic rotation.
    """
    u = np.asarray(u_grid, dtype=float)
    v = np.asarray(v_grid, dtype=float)
    if u.ndim != 2 or v.ndim != 2 or u.shape != v.shape or u.shape[0] < 2:
        return 0.0
    _, dv_dx = np.gradient(v, dy_m, dx_m)
    du_drow, _ = np.gradient(u, dy_m, dx_m)
    du_dy = -du_drow
    vort = (dv_dx - du_dy) * 1e5
    cy, cx = u.shape[0] // 2, u.shape[1] // 2
    return float(round(float(vort[cy, cx]), 2))


def compute_rossby_wave_index(
    u_grid: np.ndarray | list[list[float]],
    v_grid: np.ndarray | list[list[float]],
) -> float:
    """Compute Rossby planetary wave meridional waviness index (0..100).

    High index (> 50) indicates strong meandering meridional flow (blocking/troughs).
    Low index (< 25) indicates fast zonal (westerly) laminar flow.
    """
    u = np.asarray(u_grid, dtype=float)
    v = np.asarray(v_grid, dtype=float)
    if u.ndim != 2 or v.ndim != 2 or u.shape != v.shape or u.size == 0:
        return 0.0
    mean_abs_v = float(np.mean(np.abs(v)))
    mean_speed = float(np.mean(np.hypot(u, v)))
    if mean_speed < 0.1:
        return 0.0
    ratio = min(1.0, mean_abs_v / mean_speed)
    return float(round(ratio * 100.0, 1))


def compute_high_altitude_cavitation_index(
    elevation_m: float,
    temp_c: float,
    wind_mps: float,
    pressure_delta_hpa: float,
) -> float:
    """Compute the High-Altitude Cavitation / Boilover Index (0..100).

    At high elevations (e.g. Denver 1609m / 5280ft or Rocky mountain passes),
    ambient atmospheric pressure is substantially lower than sea level.
    This reduces the boiling point of turkey brine/water, accelerates vapor
    cavitation in pumps/plumbing, and heightens barometric volatility during
    lee-side cyclogenesis.

    Parameters
    ----------
    elevation_m:
        Surface terrain elevation in meters.
    temp_c:
        Local temperature in Celsius.
    wind_mps:
        Local wind speed in meters per second.
    pressure_delta_hpa:
        6-hour barometric pressure change in hPa.

    Returns
    -------
    float:
        Cavitation boilover index between 0.0 and 100.0.
    """
    # Baseline altitude component: ~24.1 pts for Denver (1609m), ~45 pts at 3000m
    alt_pts = max(0.0, elevation_m / 1000.0) * 15.0

    # Rapid pressure drop lowers the local boiling point even further
    drop_pts = max(0.0, -pressure_delta_hpa) * 4.2

    # Bernoulli pressure depression and mechanical turbulence from strong winds
    wind_pts = max(0.0, wind_mps - 4.5) * 1.9

    # Thermal volatility: hot brine volatility or sub-zero freezing crystallization
    if temp_c > 22.0:
        temp_pts = min(20.0, (temp_c - 22.0) * 1.6)
    elif temp_c < -4.0:
        temp_pts = min(15.0, abs(temp_c + 4.0) * 0.9)
    else:
        temp_pts = 0.0

    raw_score = alt_pts + drop_pts + wind_pts + temp_pts
    return float(round(max(0.0, min(100.0, raw_score)), 1))


def _latest_gfs_cycle(now_utc: datetime | None = None, offset_hours: int = 6) -> datetime:
    """Return a naive UTC datetime aligned to a 6-hour GFS synoptic cycle."""
    ref = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc) - timedelta(
        hours=offset_hours
    )
    aligned_hour = (ref.hour // 6) * 6
    return datetime(ref.year, ref.month, ref.day, aligned_hour, 0, 0)


def _generate_synthetic_lee_cyclogenesis_tensor(
    center_name: str,
    lat: float,
    lon: float,
    elevation_m: float,
) -> SynopticGrid:
    """Generate a physically coherent 11x11 Front Range lee-cyclogenesis tensor."""
    lat_c = max(-88.5, min(88.5, float(lat)))
    lon_c = ((float(lon) + 180.0) % 360.0) - 180.0
    # 11 points: row 0 is North (+1.25 deg), row 10 is South (-1.25 deg)
    lats = [round(lat_c + (5 - i) * 0.25, 4) for i in range(11)]
    # col 0 is West (-1.25 deg), col 10 is East (+1.25 deg)
    lons = [round(lon_c + (j - 5) * 0.25, 4) for j in range(11)]

    msl_grid: list[list[float]] = []
    temp_grid: list[list[float]] = []
    u_grid: list[list[float]] = []
    v_grid: list[list[float]] = []
    wind_speed_grid: list[list[float]] = []

    # Cyclone center slightly east-southeast of Front Range (eastern plains low)
    x0, y0 = 0.35, -0.25

    for i in range(11):
        # Normalized coordinates: y_norm from -1 (South) to +1 (North)
        y_norm = (5 - i) / 5.0
        row_msl: list[float] = []
        row_temp: list[float] = []
        row_u: list[float] = []
        row_v: list[float] = []
        row_spd: list[float] = []

        for j in range(11):
            # x_norm from -1 (West / Rockies) to +1 (East / Plains)
            x_norm = (j - 5) / 5.0
            r = math.hypot(x_norm - x0, y_norm - y0)

            # 1. MSL pressure: lee low ~996 hPa, ridge over mountains ~1012 hPa
            p_val = 997.2 + 13.0 * math.tanh(1.8 * r) - 2.8 * x_norm + 1.8 * y_norm
            row_msl.append(round(p_val, 2))

            # 2. Temperature: Arctic air plunging from NW (-12C), warm plains to SE (+12C)
            t_val = 1.2 + 9.2 * x_norm - 10.8 * y_norm - 3.4 * math.exp(-2.2 * (r**2))
            row_temp.append(round(t_val, 2))

            # 3. Wind vectors: Downslope westerly jet across Rockies + cyclonic vortex
            u_downslope = 13.8 * math.exp(-0.85 * ((x_norm + 0.35) ** 2)) + 3.8
            u_vortex = -8.2 * (y_norm - y0) * math.exp(-1.6 * (r**2))
            v_vortex = 9.4 * (x_norm - x0) * math.exp(-1.6 * (r**2))
            v_ambient = -3.2 * y_norm

            u_val = u_downslope + u_vortex
            v_val = v_vortex + v_ambient
            spd_val = math.hypot(u_val, v_val)

            row_u.append(round(u_val, 2))
            row_v.append(round(v_val, 2))
            row_spd.append(round(spd_val, 2))

        msl_grid.append(row_msl)
        temp_grid.append(row_temp)
        u_grid.append(row_u)
        v_grid.append(row_v)
        wind_speed_grid.append(row_spd)

    phi_rad = math.radians(lat)
    dy_m = 0.25 * 111132.0
    dx_m = 0.25 * 111132.0 * math.cos(phi_rad)
    dy_km = dy_m / 1000.0
    dx_km = dx_m / 1000.0

    grad = compute_pressure_gradient(msl_grid, dx_km=dx_km, dy_km=dy_km)
    div = compute_wind_divergence(u_grid, v_grid, dx_m=dx_m, dy_m=dy_m)
    adv = compute_thermal_advection(u_grid, v_grid, temp_grid, dx_m=dx_m, dy_m=dy_m)
    vort = compute_relative_vorticity(u_grid, v_grid, dx_m=dx_m, dy_m=dy_m)
    rossby = compute_rossby_wave_index(u_grid, v_grid)

    center_t = temp_grid[5][5]
    center_spd = wind_speed_grid[5][5]
    center_u = u_grid[5][5]
    center_v = v_grid[5][5]
    center_msl = msl_grid[5][5]
    # In lee cyclogenesis, barometric pressure is plunging (~ -5.8 hPa/6h)
    pressure_delta = -5.8
    cavit = compute_high_altitude_cavitation_index(
        elevation_m=elevation_m,
        temp_c=center_t,
        wind_mps=center_spd,
        pressure_delta_hpa=pressure_delta,
    )
    sfc_p = compute_surface_pressure_hypsometric(center_msl, elevation_m, center_t)
    boil_c = compute_boiling_point_c(sfc_p)
    chinook = compute_chinook_index(
        u_mps=center_u,
        v_mps=center_v,
        elevation_m=elevation_m,
        pressure_gradient_hpa_per_100km=grad,
        temp_c=center_t,
    )

    return SynopticGrid(
        center_name=center_name,
        center_lat=lat,
        center_lon=lon,
        lats=lats,
        lons=lons,
        msl_grid=msl_grid,
        temp_grid=temp_grid,
        u_grid=u_grid,
        v_grid=v_grid,
        wind_speed_grid=wind_speed_grid,
        pressure_gradient_hpa_per_100km=grad,
        wind_divergence_1e5_per_s=div,
        thermal_advection_c_per_hr=adv,
        cavitation_boilover_index=cavit,
        elevation_m=elevation_m,
        provenance_cycle="MOCK-GFS-LEE-CYCLO-0.25DEG-20261124Z",
        chinook_index=chinook,
        boiling_point_c=boil_c,
        relative_vorticity_1e5_per_s=vort,
        rossby_wave_index=rossby,
    )


def fetch_synoptic_tensor(
    lat: float,
    lon: float,
    location_name: str = "Denver Front Range (Rockies)",
    elevation_m: float = 1609.0,
    mock: bool = False,
) -> SynopticGrid:
    """Fetch or synthesize an 11x11 synoptic spatial grid and atmospheric tensor.

    Parameters
    ----------
    lat:
        Target center latitude in degrees.
    lon:
        Target center longitude in degrees (-180..180 or 0..360).
    location_name:
        Descriptive label for the grid center point.
    elevation_m:
        Center location surface elevation in meters.
    mock:
        When True, returns a deterministic synthetic 11x11 lee-cyclogenesis tensor.
        When False, fetches 0.25-degree analysis data from earth2studio.data.GFS.

    Returns
    -------
    SynopticGrid:
        Processed 11x11 synoptic tensor diagnostics and grid matrices.
    """
    lat_c = round(max(-88.5, min(88.5, float(lat))), 4)
    lon_c = round(((float(lon) + 180.0) % 360.0) - 180.0, 4)
    cache_key = (lat_c, lon_c, location_name.strip(), round(float(elevation_m), 1), mock)
    now = time.monotonic()

    with _SYNOPTIC_CACHE_LOCK:
        if cache_key in _SYNOPTIC_CACHE:
            ts, cached_grid = _SYNOPTIC_CACHE[cache_key]
            if now - ts < _CACHE_TTL_SECONDS:
                logger.debug(
                    f"Returning cached synoptic grid for {location_name} (age {now - ts:.1f}s)"
                )
                return cached_grid

    if mock:
        logger.debug(
            f"Generating mock synoptic tensor for {location_name} at ({lat}, {lon})"
        )
        res = _generate_synthetic_lee_cyclogenesis_tensor(
            center_name=location_name,
            lat=lat_c,
            lon=lon_c,
            elevation_m=elevation_m,
        )
        with _SYNOPTIC_CACHE_LOCK:
            _SYNOPTIC_CACHE[cache_key] = (now, res)
        return res

    logger.info(
        f"Fetching live Earth2Studio GFS synoptic tensor for {location_name} at ({lat}, {lon})"
    )

    gfs_cls = GFS
    if gfs_cls is None:
        try:
            from earth2studio.data import GFS as _GFS

            gfs_cls = _GFS
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(
                f"earth2studio.data.GFS is not available: {exc}"
            ) from exc

    # Target 11x11 grid definition
    lats = [round(lat_c + (5 - i) * 0.25, 4) for i in range(11)]
    lons = [round(lon_c + (j - 5) * 0.25, 4) for j in range(11)]

    last_exc: Exception | None = None
    for offset in (6, 12):
        cycle_time = _latest_gfs_cycle(offset_hours=offset)
        try:
            ds = gfs_cls(source="aws", cache=True, verbose=False)
            da: xr.DataArray = ds([cycle_time], SYNOPTIC_VARIABLES)

            # Handle 0..360 vs -180..180 longitude conventions
            lon_vals = da.coords["lon"].values
            is_pos_lon = float(np.nanmin(lon_vals)) >= 0.0
            query_lons = [
                (lo % 360.0) if is_pos_lon else (((lo + 180.0) % 360.0) - 180.0)
                for lo in lons
            ]

            # Nearest-neighbor selection for the 11x11 bounding box
            sub_da = da.sel(lat=lats, lon=query_lons, method="nearest")
            if "time" in sub_da.dims:
                sub_da = sub_da.isel(time=0)

            msl_arr = (sub_da.sel(variable="msl").values / 100.0).round(2)
            temp_arr = (sub_da.sel(variable="t2m").values - 273.15).round(2)
            u_arr = sub_da.sel(variable="u10m").values.round(2)
            v_arr = sub_da.sel(variable="v10m").values.round(2)
            spd_arr = np.hypot(u_arr, v_arr).round(2)

            msl_grid = msl_arr.tolist()
            temp_grid = temp_arr.tolist()
            u_grid = u_arr.tolist()
            v_grid = v_arr.tolist()
            wind_speed_grid = spd_arr.tolist()

            phi_rad = math.radians(lat)
            dy_m = 0.25 * 111132.0
            dx_m = 0.25 * 111132.0 * math.cos(phi_rad)
            dy_km = dy_m / 1000.0
            dx_km = dx_m / 1000.0

            grad = compute_pressure_gradient(msl_grid, dx_km=dx_km, dy_km=dy_km)
            div = compute_wind_divergence(u_grid, v_grid, dx_m=dx_m, dy_m=dy_m)
            adv = compute_thermal_advection(
                u_grid, v_grid, temp_grid, dx_m=dx_m, dy_m=dy_m
            )
            vort = compute_relative_vorticity(u_grid, v_grid, dx_m=dx_m, dy_m=dy_m)
            rossby = compute_rossby_wave_index(u_grid, v_grid)

            center_t = float(temp_arr[5, 5])
            center_spd = float(spd_arr[5, 5])
            center_u = float(u_arr[5, 5])
            center_v = float(v_arr[5, 5])
            center_msl = float(msl_arr[5, 5])
            cavit = compute_high_altitude_cavitation_index(
                elevation_m=elevation_m,
                temp_c=center_t,
                wind_mps=center_spd,
                pressure_delta_hpa=-3.0,
            )
            sfc_p = compute_surface_pressure_hypsometric(center_msl, elevation_m, center_t)
            boil_c = compute_boiling_point_c(sfc_p)
            chinook = compute_chinook_index(
                u_mps=center_u,
                v_mps=center_v,
                elevation_m=elevation_m,
                pressure_gradient_hpa_per_100km=grad,
                temp_c=center_t,
            )

            cycle_str = cycle_time.strftime("%Y%m%d%H")
            grid = SynopticGrid(
                center_name=location_name,
                center_lat=lat_c,
                center_lon=lon_c,
                lats=lats,
                lons=lons,
                msl_grid=msl_grid,
                temp_grid=temp_grid,
                u_grid=u_grid,
                v_grid=v_grid,
                wind_speed_grid=wind_speed_grid,
                pressure_gradient_hpa_per_100km=grad,
                wind_divergence_1e5_per_s=div,
                thermal_advection_c_per_hr=adv,
                cavitation_boilover_index=cavit,
                elevation_m=elevation_m,
                provenance_cycle=f"NOAA-GFS-AWS-0.25DEG-{cycle_str}Z",
                chinook_index=chinook,
                boiling_point_c=boil_c,
                relative_vorticity_1e5_per_s=vort,
                rossby_wave_index=rossby,
            )
            with _SYNOPTIC_CACHE_LOCK:
                _SYNOPTIC_CACHE[cache_key] = (now, grid)
            return grid
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                f"GFS synoptic fetch failed for cycle {cycle_time.isoformat()}Z: {exc}"
            )
            last_exc = exc

    raise RuntimeError(
        f"Failed to fetch live GFS synoptic tensor for {location_name}: {last_exc}"
    ) from last_exc
