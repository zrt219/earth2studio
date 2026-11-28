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

"""Sprite-native bunker checkpoint timeline for Barometric Uncle."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import threading
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from loguru import logger

_CHECKPOINT_ID_PATTERN = re.compile(r"\b([a-zA-Z0-9][a-zA-Z0-9_-]{5,63})\b")


@dataclass(frozen=True)
class CheckpointRecord:
    """Single bunker checkpoint entry persisted in the timeline."""

    checkpoint_id: str
    timestamp_iso: str
    reason: str
    max_risk_score: float
    risk_level: str
    source: str  # "sprite_cli" or "local_sim"

    def to_dict(self) -> dict[str, Any]:
        """Serialize the checkpoint record to a JSON-compatible dictionary."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CheckpointRecord:
        """Reconstruct a CheckpointRecord from a dictionary."""
        return cls(
            checkpoint_id=str(data["checkpoint_id"]),
            timestamp_iso=str(data["timestamp_iso"]),
            reason=str(data["reason"]),
            max_risk_score=float(data.get("max_risk_score", 0.0)),
            risk_level=str(data.get("risk_level", "LOW")),
            source=str(data.get("source", "local_sim")),
        )


class BunkerTimeline:
    """Thread-safe JSONL-backed checkpoint timeline for Fly.io Sprite bunkers."""

    def __init__(self, state_dir: Path | None = None) -> None:
        self._state_dir = state_dir if state_dir is not None else Path.cwd() / ".bunker_state"
        self._timeline_path = self._state_dir / "timeline.jsonl"
        self._lock = threading.Lock()

    @property
    def timeline_path(self) -> Path:
        """Return the path to the backing timeline.jsonl file."""
        return self._timeline_path

    def _try_sprite_cli_checkpoint(self, reason: str) -> str | None:
        """Attempt to create a checkpoint via the Fly.io `sprite` CLI if available."""
        sprite_bin = shutil.which("sprite")
        if not sprite_bin:
            logger.debug("sprite CLI not found on PATH; falling back to local_sim checkpoint")
            return None

        try:
            proc = subprocess.run(  # noqa: S603
                [sprite_bin, "checkpoint", "create"],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"sprite checkpoint create failed ({exc}); falling back to local_sim")
            return None

        if proc.returncode != 0:
            logger.warning(
                f"sprite checkpoint create exited with code {proc.returncode}: "
                f"{proc.stderr.strip()}"
            )
            return None

        stdout = proc.stdout.strip()
        if stdout:
            # Prefer the last token that looks like a checkpoint identifier.
            for line in reversed(stdout.splitlines()):
                matches = _CHECKPOINT_ID_PATTERN.findall(line.strip())
                if matches:
                    chk_id = matches[-1]
                    logger.info(
                        f"Created sprite CLI checkpoint {chk_id} for reason={reason!r}"
                    )
                    return chk_id

        fallback_id = f"sprite-chk-{uuid.uuid4().hex[:8]}"
        logger.info(f"Created sprite CLI checkpoint {fallback_id} for reason={reason!r}")
        return fallback_id

    def create_checkpoint(
        self,
        reason: str,
        max_risk_score: float = 0.0,
        risk_level: str = "LOW",
        use_sprite_cli: bool = False,
    ) -> CheckpointRecord:
        """Create and persist a new bunker checkpoint record."""
        source = "local_sim"
        checkpoint_id: str | None = None

        if use_sprite_cli:
            checkpoint_id = self._try_sprite_cli_checkpoint(reason)
            if checkpoint_id is not None:
                source = "sprite_cli"

        if checkpoint_id is None:
            checkpoint_id = f"bunker-chk-{uuid.uuid4().hex[:8]}"
            source = "local_sim"

        record = CheckpointRecord(
            checkpoint_id=checkpoint_id,
            timestamp_iso=datetime.now(timezone.utc).isoformat(),
            reason=reason,
            max_risk_score=round(float(max_risk_score), 2),
            risk_level=str(risk_level).upper(),
            source=source,
        )

        with self._lock:
            self._state_dir.mkdir(parents=True, exist_ok=True)
            with self._timeline_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(record.to_dict(), sort_keys=True) + "\n")

        logger.info(
            f"Recorded bunker checkpoint {record.checkpoint_id} "
            f"[{record.source}] risk={record.max_risk_score} ({record.risk_level})"
        )
        return record

    def list_checkpoints(self) -> list[CheckpointRecord]:
        """Return all persisted checkpoints in chronological order."""
        with self._lock:
            if not self._timeline_path.exists():
                return []
            raw_lines = self._timeline_path.read_text(encoding="utf-8").splitlines()

        records: list[CheckpointRecord] = []
        for idx, line in enumerate(raw_lines, start=1):
            stripped = line.strip()
            if not stripped:
                continue
            try:
                payload = json.loads(stripped)
                records.append(CheckpointRecord.from_dict(payload))
            except Exception as exc:  # noqa: BLE001
                logger.warning(f"Skipping malformed timeline.jsonl line {idx}: {exc}")
        return records

    def diff_latest(self) -> dict[str, Any]:
        """Return risk score delta and risk level transition between the last two checkpoints."""
        records = self.list_checkpoints()
        if len(records) < 2:
            return {"available": False}

        previous = records[-2]
        current = records[-1]
        delta = round(current.max_risk_score - previous.max_risk_score, 2)
        summary = (
            f"{previous.risk_level} ({previous.max_risk_score:.0f}) -> "
            f"{current.risk_level} ({current.max_risk_score:.0f}) "
            f"[{'+' if delta >= 0 else ''}{delta:.1f} pts"
            f"{' — ESCALATED' if delta > 0 else (' — RECOVERED' if delta < 0 else ' — UNCHANGED')}]"
        )

        return {
            "available": True,
            "previous_id": previous.checkpoint_id,
            "current_id": current.checkpoint_id,
            "previous_risk_score": previous.max_risk_score,
            "current_risk_score": current.max_risk_score,
            "risk_score_delta": delta,
            "previous_risk_level": previous.risk_level,
            "current_risk_level": current.risk_level,
            "risk_level_transition": f"{previous.risk_level} -> {current.risk_level}",
            "escalated": delta > 0.0,
            "summary": summary,
        }
