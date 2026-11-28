#!/usr/bin/env bash
# SPDX-FileCopyrightText: Copyright (c) 2024-2026 NVIDIA CORPORATION & AFFILIATES.
# SPDX-FileCopyrightText: All rights reserved.
# SPDX-License-Identifier: Apache-2.0

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PKG_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
APP_ROOT="$(cd "${PKG_DIR}/.." && pwd)"

export PYTHONPATH="${APP_ROOT}:${PYTHONPATH:-}"
export HOST="${HOST:-0.0.0.0}"
export PORT="${PORT:-8080}"

# Default to safe mock mode when no external LLM connector ID is provisioned
if [ -z "${SPRITES_LLM_CONNECTION_ID:-}" ] && [ -z "${BAROMETRIC_LLM_CONNECTION_ID:-}" ]; then
    export BAROMETRIC_MOCK_MODE="${BAROMETRIC_MOCK_MODE:-true}"
fi

echo "[barometric-uncle] APP_ROOT=${APP_ROOT}"
echo "[barometric-uncle] Checking Python runtime and dependencies..."

PYTHON_BIN="python3"
if ! command -v "${PYTHON_BIN}" >/dev/null 2>&1; then
    PYTHON_BIN="python"
fi

if ! "${PYTHON_BIN}" -c "import fastapi, uvicorn, httpx, loguru, numpy, xarray, earth2studio, reportlab, matplotlib, pypdf" >/dev/null 2>&1; then
    echo "[barometric-uncle] Installing dependencies from ${PKG_DIR}/pyproject.toml..."
    if command -v uv >/dev/null 2>&1; then
        uv pip install --system --no-cache -e "${PKG_DIR}"
    else
        "${PYTHON_BIN}" -m pip install --no-cache-dir -e "${PKG_DIR}"
    fi
else
    echo "[barometric-uncle] All required dependencies already installed."
fi

echo "[barometric-uncle] Starting server on ${HOST}:${PORT}..."
cd "${APP_ROOT}"
exec "${PYTHON_BIN}" -m hacksgiving_agent.server
