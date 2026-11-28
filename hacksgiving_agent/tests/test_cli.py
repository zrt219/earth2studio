# SPDX-FileCopyrightText: Copyright (c) 2024-2026 NVIDIA CORPORATION & AFFILIATES.
# SPDX-FileCopyrightText: All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Unit tests for the Barometric Uncle Cyber-Bunker Terminal CLI."""

from __future__ import annotations

from pathlib import Path

from hacksgiving_agent.cli import main


def test_cli_scan(tmp_path: Path, capsys) -> None:
    """CLI scan runs and outputs telemetry table."""
    exit_code = main(["scan", "--mock", "--state-dir", str(tmp_path)])
    assert exit_code == 0
    captured = capsys.readouterr().out
    assert "LOCATIONS WATCHLIST" in captured
    assert "WEIRD UNCLE BRIEFING" in captured


def test_cli_ask(tmp_path: Path, capsys) -> None:
    """CLI ask queries Bunker Radio with tools."""
    exit_code = main(["ask", "compare my cities for fryer safety", "--mock", "--state-dir", str(tmp_path)])
    assert exit_code == 0
    captured = capsys.readouterr().out
    assert "[Radio In]" in captured
    assert "[Uncle Answer]" in captured


def test_cli_checkpoint_and_timeline(tmp_path: Path, capsys) -> None:
    """CLI checkpoint creates snapshots and timeline prints history with transitions."""
    exit_code1 = main(["checkpoint", "Initial Snapshot", "--mock", "--state-dir", str(tmp_path)])
    assert exit_code1 == 0
    exit_code2 = main(["checkpoint", "Storm Escalation", "--mock", "--state-dir", str(tmp_path)])
    assert exit_code2 == 0
    exit_code3 = main(["timeline", "--mock", "--state-dir", str(tmp_path)])
    assert exit_code3 == 0
    captured = capsys.readouterr().out
    assert "BUNKER TIMELINE" in captured
    assert "Latest Transition:" in captured
    assert "None -> None" not in captured
    assert "Initial Snapshot" in captured
    assert "Storm Escalation" in captured


def test_cli_status(tmp_path: Path, capsys) -> None:
    """CLI status prints zero-secret proof."""
    exit_code = main(["status", "--mock", "--state-dir", str(tmp_path)])
    assert exit_code == 0
    captured = capsys.readouterr().out
    assert "ZERO-SECRET AUDIT PROOF" in captured
    assert "ZERO RAW SECRETS IN SPRITE" in captured


def test_cli_card(tmp_path: Path) -> None:
    """CLI card exports an SVG card."""
    out_svg = tmp_path / "card.svg"
    exit_code = main(["card", str(out_svg), "--mock", "--state-dir", str(tmp_path)])
    assert exit_code == 0
    assert out_svg.exists()
    svg_text = out_svg.read_text(encoding="utf-8")
    assert "<svg" in svg_text
    assert "BAROMETRIC UNCLE" in svg_text


def test_cli_synoptic(tmp_path: Path, capsys) -> None:
    """CLI synoptic prints 11x11 tensor diagnostics and exports SVG when requested."""
    svg_out = tmp_path / "synoptic_radar.svg"
    exit_code = main(["synoptic", "denver", "--svg", str(svg_out), "--mock", "--state-dir", str(tmp_path)])
    assert exit_code == 0
    captured = capsys.readouterr().out
    assert "SYNOPTIC TENSOR: Denver Front Range" in captured
    assert "Pressure Gradient:" in captured
    assert "Boiling Point:" in captured
    assert "Cavitation Index:" in captured
    assert "11x11 Mean Sea Level Pressure Grid" in captured
    assert svg_out.exists()
    svg_content = svg_out.read_text(encoding="utf-8")
    assert "<svg" in svg_content
    assert "SYNOPTIC TENSOR RADAR" in svg_content
