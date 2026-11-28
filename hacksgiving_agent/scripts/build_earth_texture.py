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

"""Fetch, process, and verify real satellite Earth textures for the 3D WebGL globe.

Sources (equirectangular projection, lon [-180, 180], lat [90, -90]):
- earth_map.jpg (8192x4096 RGB JPEG):
    SolarSystemScope 8K Earth Daymap (derived from NASA Blue Marble Next Generation).
    https://www.solarsystemscope.com/textures/download/8k_earth_daymap.jpg
- earth_bump.jpg (2048x1024 grayscale JPEG):
    Three-globe / NASA SRTM + GEBCO topographic elevation map.
    https://unpkg.com/three-globe/example/img/earth-topology.png
- earth_specular.jpg (2048x1024 RGB JPEG):
    Three.js / Natural Earth ocean specular mask (white = ocean, black = land).
    https://raw.githubusercontent.com/mrdoob/three.js/dev/examples/textures/planets/earth_specular_2048.jpg
- earth_clouds.png (4096x2048 transparent palette PNG):
    SolarSystemScope 8K Earth Clouds (derived from NASA Visible Earth cloud composite).
    https://www.solarsystemscope.com/textures/download/8k_earth_clouds.jpg
- earth_map.png (1024x512 RGB PNG):
    Downsampled real satellite PNG fallback for legacy routes/tests (>50 KB).
"""

from __future__ import annotations

import argparse
import shutil
import tempfile
import urllib.request
from pathlib import Path
from typing import Final

import numpy as np
from numpy.typing import NDArray
from PIL import Image

Image.MAX_IMAGE_PIXELS = None

MAX_TOTAL_BYTES: Final[int] = 8 * 1024 * 1024  # 8 MB total budget for fast serving
MIN_COLOR_WIDTH: Final[int] = 2048
MIN_FALLBACK_PNG_BYTES: Final[int] = 50_000

TEXTURE_SOURCES: Final[dict[str, str]] = {
    "8k_earth_daymap.jpg": "https://www.solarsystemscope.com/textures/download/8k_earth_daymap.jpg",
    "earth_topology.png": "https://unpkg.com/three-globe/example/img/earth-topology.png",
    "earth_specular_2048.jpg": (
        "https://raw.githubusercontent.com/mrdoob/three.js/dev/examples/textures/planets/earth_specular_2048.jpg"
    ),
    "8k_earth_clouds.jpg": "https://www.solarsystemscope.com/textures/download/8k_earth_clouds.jpg",
}

REQUIRED_OUTPUTS: Final[tuple[str, ...]] = (
    "earth_map.jpg",
    "earth_bump.jpg",
    "earth_specular.jpg",
    "earth_clouds.png",
    "earth_map.png",
)


def fetch_url(url: str, dest: Path, timeout: float = 60.0) -> Path:
    """Download a remote HTTPS texture asset to ``dest`` atomically."""
    if not url.startswith("https://"):
        raise ValueError(f"Only HTTPS URLs are permitted, got: {url}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(  # noqa: S310
        url,
        headers={"User-Agent": "Earth2Studio-HacksgivingAgent/1.0"},
    )
    tmp_path = dest.with_suffix(dest.suffix + ".tmp")
    with urllib.request.urlopen(req, timeout=timeout) as resp, tmp_path.open("wb") as out_file:  # noqa: S310
        shutil.copyfileobj(resp, out_file)
    tmp_path.replace(dest)
    return dest


def _build_cloud_png(src_path: Path, dest_path: Path, size: tuple[int, int] = (4096, 2048)) -> None:
    """Convert an equirectangular cloud brightness map into a transparent RGBA palette PNG."""
    with Image.open(src_path) as raw:
        clouds_l = raw.convert("L").resize(size, Image.Resampling.LANCZOS)

    alpha = np.asarray(clouds_l, dtype=np.float32)
    alpha = np.clip((alpha - 12.0) * (255.0 / 243.0), 0.0, 255.0).astype(np.uint8)
    # Quantize alpha into 64 smooth levels so palette PNG stays compact (~1.3 MB at 4K).
    alpha_q = (alpha // 4) * 4

    rgba: NDArray[np.uint8] = np.zeros((size[1], size[0], 4), dtype=np.uint8)
    rgba[..., :3] = 255
    rgba[..., 3] = alpha_q

    img_rgba = Image.fromarray(rgba, mode="RGBA")
    img_pal = img_rgba.quantize(colors=64, method=Image.Quantize.FASTOCTREE)
    img_pal.save(dest_path, format="PNG", optimize=True)


def _build_bump_jpg(src_path: Path, dest_path: Path) -> None:
    """Convert topographic elevation PNG into a compact progressive grayscale JPEG."""
    with Image.open(src_path) as raw:
        bump = raw.convert("L")
        bump.save(dest_path, format="JPEG", quality=85, optimize=True, progressive=True)


def _build_fallback_png(src_jpg: Path, dest_png: Path, size: tuple[int, int] = (1024, 512)) -> None:
    """Create a real satellite PNG fallback (>50 KB) for legacy /static/earth_map.png consumers."""
    with Image.open(src_jpg) as raw:
        resized = raw.convert("RGB").resize(size, Image.Resampling.LANCZOS)
        resized.save(dest_png, format="PNG", optimize=True)


def build_earth_textures(
    static_dir: Path,
    cache_dir: Path | None = None,
    force: bool = False,
) -> dict[str, Path]:
    """Fetch, process, and write all real satellite Earth textures into ``static_dir``."""
    static_dir.mkdir(parents=True, exist_ok=True)
    owned_tmp: tempfile.TemporaryDirectory[str] | None = None
    if cache_dir is None:
        owned_tmp = tempfile.TemporaryDirectory(prefix="e2s_earth_src_")
        work_cache = Path(owned_tmp.name)
    else:
        cache_dir.mkdir(parents=True, exist_ok=True)
        work_cache = cache_dir

    try:
        cached_files: dict[str, Path] = {}
        for filename, url in TEXTURE_SOURCES.items():
            target = work_cache / filename
            if force or not target.exists() or target.stat().st_size == 0:
                fetch_url(url, target)
            cached_files[filename] = target

        earth_map_jpg = static_dir / "earth_map.jpg"
        shutil.copyfile(cached_files["8k_earth_daymap.jpg"], earth_map_jpg)

        earth_specular_jpg = static_dir / "earth_specular.jpg"
        shutil.copyfile(cached_files["earth_specular_2048.jpg"], earth_specular_jpg)

        earth_bump_jpg = static_dir / "earth_bump.jpg"
        _build_bump_jpg(cached_files["earth_topology.png"], earth_bump_jpg)

        earth_clouds_png = static_dir / "earth_clouds.png"
        _build_cloud_png(cached_files["8k_earth_clouds.jpg"], earth_clouds_png, size=(4096, 2048))

        earth_map_png = static_dir / "earth_map.png"
        _build_fallback_png(earth_map_jpg, earth_map_png, size=(1024, 512))

        return {name: static_dir / name for name in REQUIRED_OUTPUTS}
    finally:
        if owned_tmp is not None:
            owned_tmp.cleanup()


def verify_earth_textures(
    static_dir: Path,
    max_total_bytes: int = MAX_TOTAL_BYTES,
) -> dict[str, tuple[int, int, str, int]]:
    """Verify all Earth texture files exist, decode cleanly, and fit within the size budget."""
    results: dict[str, tuple[int, int, str, int]] = {}
    total_bytes = 0

    for name in REQUIRED_OUTPUTS:
        path = static_dir / name
        if not path.is_file():
            raise FileNotFoundError(f"Missing required Earth texture: {path}")
        size_bytes = path.stat().st_size
        total_bytes += size_bytes

        with Image.open(path) as img:
            img.verify()
        with Image.open(path) as img:
            width, height = img.size
            fmt = str(img.format or "UNKNOWN")

        if name == "earth_map.jpg" and width < MIN_COLOR_WIDTH:
            raise ValueError(f"{name} width {width}px is below minimum {MIN_COLOR_WIDTH}px")
        if name == "earth_map.png" and size_bytes <= MIN_FALLBACK_PNG_BYTES:
            raise ValueError(f"{name} size {size_bytes}B must exceed {MIN_FALLBACK_PNG_BYTES}B")

        results[name] = (width, height, fmt, size_bytes)

    if total_bytes >= max_total_bytes:
        raise ValueError(f"Combined texture size {total_bytes}B exceeds budget {max_total_bytes}B")

    return results


def build_earth_texture(output_path: Path) -> Path:
    """Backwards-compatible wrapper that builds all Earth textures into ``output_path.parent``."""
    build_earth_textures(output_path.parent)
    return output_path


def main() -> None:
    """CLI entry point for fetching, building, and verifying Earth textures."""
    parser = argparse.ArgumentParser(description="Build and verify real satellite Earth textures.")
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=None,
        help="Optional directory to cache downloaded source textures.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-download source textures even if cached.",
    )
    parser.add_argument(
        "--verify-only",
        action="store_true",
        help="Only verify existing textures in hacksgiving_agent/static/ without downloading.",
    )
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parents[2]
    static_dir = repo_root / "hacksgiving_agent" / "static"

    if not args.verify_only:
        build_earth_textures(static_dir=static_dir, cache_dir=args.cache_dir, force=args.force)

    summary = verify_earth_textures(static_dir=static_dir)
    total_bytes = sum(item[3] for item in summary.values())
    for name, (width, height, fmt, size_bytes) in summary.items():
        print(f"{name}: {width}x{height} {fmt} ({size_bytes} bytes, {size_bytes / 1024 / 1024:.2f} MB)")
    print(f"Total: {total_bytes} bytes ({total_bytes / 1024 / 1024:.2f} MB / {MAX_TOTAL_BYTES / 1024 / 1024:.2f} MB max)")


if __name__ == "__main__":
    main()
