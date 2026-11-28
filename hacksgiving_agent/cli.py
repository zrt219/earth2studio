# SPDX-FileCopyrightText: Copyright (c) 2024-2026 NVIDIA CORPORATION & AFFILIATES.
# SPDX-FileCopyrightText: All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Interactive Cyber-Bunker Terminal CLI for Barometric Uncle."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from hacksgiving_agent.agent import BarometricUncleAgent
from hacksgiving_agent.cards import render_briefing_card_svg
from hacksgiving_agent.connectors import GatewayConfig, verify_zero_secrets_in_env

ASCII_BANNER = r"""
  ____                               _        _        _   _            _      
 | __ )  __ _ _ __ ___  _ __ ___   ___| |_ _ __(_) ___  | | | |_ __   ___| | ___ 
 |  _ \ / _` | '__/ _ \| '_ ` _ \ / _ \ __| '__| |/ __| | | | | '_ \ / __| |/ _ \
 | |_) | (_| | | | (_) | | | | | |  __/ |_| |  | | (__  | |_| | | | | (__| |  __/
 |____/ \__,_|_|  \___/|_| |_| |_|\___|\__|_|  |_|\___|  \___/|_| |_|\___|_|\___|
  >>> [900,000IQ FLY.IO SPRITE EDITION // ZERO SECRET GATEWAY AUDIT] <<<
"""


def _print_banner() -> None:
    print(ASCII_BANNER)


def _format_risk_badge(level: str, score: float) -> str:
    color_map = {
        "LOW": "\033[92m",       # Green
        "ELEVATED": "\033[93m",  # Yellow
        "SEVERE": "\033[91m",    # Red
        "BUNKER": "\033[95m",    # Magenta / Bold
    }
    reset = "\033[0m"
    color = color_map.get(level, "")
    return f"{color}[{level} - {score:.0f}/100]{reset}"


def run_scan_command(agent: BarometricUncleAgent, post_advisory: bool = False) -> None:
    """Execute a scan and display telemetry."""
    print("\n\033[96m[*] Running Earth2Studio Atmospheric Brain Scan...\033[0m")
    briefing = agent.run_scan(post_advisory_if_severe=post_advisory)
    print(f"\nTime: {briefing.timestamp_iso}")
    print(f"Turkey Brine Index:     {briefing.turkey_brine_index}")
    print(f"Commute Survival Odds:  {briefing.commute_survival_odds}")
    print(f"Action Recommendation:  {briefing.recommended_action}")
    print(f"Bunker Checkpoint:      {'RECOMMENDED' if briefing.checkpoint_recommended else 'STANDBY'}")

    print("\n--- LOCATIONS WATCHLIST ---")
    header = f"{'Location':<22} | {'Temp':<8} | {'Wind':<8} | {'MSL (hPa)':<10} | {'6h dP':<8} | {'Fryer Hazard':<18} | {'Bomb Watch':<10} | {'Risk'}"
    print(header)
    print("-" * len(header))
    for snap in briefing.atmos_report.snapshots:
        risk_str = _format_risk_badge(snap.risk_level, snap.risk_score)
        bomb_str = "\033[91mACTIVE\033[0m" if snap.bomb_cyclone_watch else "None"
        line = (
            f"{snap.location.name:<22} | "
            f"{snap.temp_c:>5.1f} C | "
            f"{snap.wind_mps:>5.1f} m/s| "
            f"{snap.msl_hpa:>8.1f} | "
            f"{snap.pressure_delta_hpa:>+6.1f} | "
            f"{snap.deep_fryer_hazard:<18} | "
            f"{bomb_str:<18} | "
            f"{risk_str}"
        )
        print(line)

    print("\n--- WEIRD UNCLE BRIEFING ---")
    print(f"\033[93m\"{briefing.briefing}\"\033[0m\n")


def run_ask_command(agent: BarometricUncleAgent, question: str) -> None:
    """Query Bunker Radio with multi-tool calling."""
    print(f"\n\033[96m[Radio In]\033[0m {question}")
    result = agent.ask_uncle(question)
    tools = result.get("tools_used", [])
    if tools:
        print("\033[94m[Tools Executed]:\033[0m")
        for t in tools:
            print(f"  -> \033[92m{t.get('tool_name')}\033[0m: {t.get('result_summary')}")
    print(f"\n\033[93m[Uncle Answer]:\033[0m {result.get('answer')}")
    print(f"\033[95m[Verdict]:\033[0m {result.get('verdict')}\n")


def run_timeline_command(agent: BarometricUncleAgent) -> None:
    """Show the Bunker Timeline and pressure diffs."""
    print("\n\033[96m--- BUNKER TIMELINE (SPRITE CHECKPOINTS) ---\033[0m")
    checkpoints = agent.timeline.list_checkpoints()
    if not checkpoints:
        print("No checkpoints recorded yet. Run `checkpoint <reason>` or scan severe weather.")
        return

    diff = agent.timeline.diff_latest()
    if diff.get("available"):
        summary = diff.get("summary")
        if summary:
            print(f"\033[93mLatest Transition:\033[0m {summary}")
        else:
            prev_lvl = diff.get("previous_risk_level", "UNKNOWN")
            curr_lvl = diff.get("current_risk_level", "UNKNOWN")
            delta = diff.get("risk_score_delta", 0.0)
            print(f"\033[93mLatest Transition:\033[0m {prev_lvl} -> {curr_lvl} (Delta: {delta:+.1f} pts)")

    for c in reversed(checkpoints):
        print(f"[{c.timestamp_iso}] {c.checkpoint_id} ({c.source}) | Risk: {c.risk_level} ({c.max_risk_score:.0f}/100) | {c.reason}")
    print()


def run_status_command(agent: BarometricUncleAgent) -> None:
    """Show zero-secret proof and connector audit log."""
    print("\n\033[96m--- ZERO-SECRET AUDIT PROOF ---\033[0m")
    proof = verify_zero_secrets_in_env()
    status_color = "\033[92mPASSED (ZERO RAW SECRETS IN SPRITE)\033[0m" if proof.get("zero_secrets") else "\033[91mFAILED (KEYS DETECTED)\033[0m"
    print(f"Sprite Status: {status_color}")
    print(f"Keys Checked:  {', '.join(proof.get('checked_vars', []))}")

    print("\n\033[96m--- OUTBOUND GATEWAY AUDIT LOG ---\033[0m")
    logs = agent.get_audit_log()
    if not logs:
        print("No gateway calls executed yet.")
    else:
        for entry in logs[-5:]:
            auth_badge = "\033[92m[AUTH: NONE]\033[0m" if not entry.get("auth_headers_sent") else "\033[91m[AUTH LEAK!]\033[0m"
            print(f"[{entry.get('timestamp_iso')}] {entry.get('method')} {entry.get('url')} -> HTTP {entry.get('status_code')} {auth_badge}")
    print()


def run_card_command(agent: BarometricUncleAgent, output_path: str = "briefing_card.svg") -> None:
    """Export the latest SVG telemetry card."""
    latest = agent.history[-1] if agent.history else agent.run_scan()
    svg = render_briefing_card_svg(latest.to_dict())
    Path(output_path).write_text(svg, encoding="utf-8")
    print(f"\033[92m[+] Saved SVG Telemetry Card to {output_path} (800x420, dark mode)\033[0m")


def run_synoptic_command(
    agent: BarometricUncleAgent,
    target: str = "denver",
    svg_out: str | None = None,
) -> None:
    """Display synoptic tensor diagnostics and optional SVG map export."""
    from hacksgiving_agent.synoptic import fetch_synoptic_tensor
    from hacksgiving_agent.synoptic_map import render_synoptic_svg

    key = target.lower().strip() if target else "denver"
    lat, lon, name, elev = 39.7392, -104.9903, "Denver Front Range (Rockies)", 1609.0
    if "chicago" in key:
        lat, lon, name, elev = 41.9742, -87.9073, "Chicago O'Hare (Midwest Hub)", 204.0
    elif "boston" in key or "corridor" in key:
        lat, lon, name, elev = 42.3656, -71.0096, "Boston Logan (Atlantic Corridor)", 6.0
    else:
        matched = next((t for t in agent.targets if key in t.name.lower()), None)
        if matched:
            lat, lon, name, elev = matched.lat, matched.lon, matched.name, matched.elevation_m

    grid = fetch_synoptic_tensor(
        lat=lat,
        lon=lon,
        location_name=name,
        elevation_m=elev,
        mock=agent.mock_atmos,
    )

    print(
        f"\n\033[96m--- SYNOPTIC TENSOR: {grid.center_name} "
        f"({grid.elevation_m:.0f}m / {int(round(grid.elevation_m * 3.28084)):,} ft) ---\033[0m"
    )
    print(f"Cycle Provenance:    {grid.provenance_cycle}")
    print(f"Pressure Gradient:  {grid.pressure_gradient_hpa_per_100km:.2f} hPa / 100 km")
    print(f"Thermal Advection:  {grid.thermal_advection_c_per_hr:+.2f} °C / hr")
    print(f"Wind Divergence:    {grid.wind_divergence_1e5_per_s:+.2f} × 10⁻⁵ s⁻¹")
    boil_c = getattr(grid, "boiling_point_c", 100.0)
    print(f"Boiling Point:      {boil_c:.1f} °C ({boil_c * 1.8 + 32.0:.1f} °F)")
    print(f"Cavitation Index:   {grid.cavitation_boilover_index:.1f} / 100")
    print(f"Chinook Index:      {getattr(grid, 'chinook_index', 0.0):.1f} / 100")

    print("\n11x11 Mean Sea Level Pressure Grid (hPa):")
    for row in grid.msl_grid:
        print(" ".join(f"{p:6.1f}" for p in row))
    print()

    if svg_out:
        svg = render_synoptic_svg(grid)
        Path(svg_out).write_text(svg, encoding="utf-8")
        print(f"\033[92m[+] Exported Synoptic Radar SVG to {svg_out} (760x500)\033[0m\n")


def interactive_repl(agent: BarometricUncleAgent) -> None:
    """Run interactive terminal prompt."""
    _print_banner()
    print("Welcome to Barometric Uncle Interactive Terminal.")
    print("Commands: scan | ask <question> | synoptic [target] | checkpoint [reason] | timeline | card | status | help | exit\n")

    while True:
        try:
            cmd_raw = input("\033[96mbunker-uncle>\033[0m ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nExiting bunker terminal.")
            break

        if not cmd_raw:
            continue
        parts = cmd_raw.split(maxsplit=1)
        action = parts[0].lower()
        arg = parts[1] if len(parts) > 1 else ""

        if action in ("exit", "quit", "q"):
            print("Standing down bunker terminal.")
            break
        elif action == "scan":
            run_scan_command(agent)
        elif action == "synoptic":
            run_synoptic_command(agent, arg or "denver")
        elif action == "ask":
            if not arg:
                print("Usage: ask <question>")
                continue
            run_ask_command(agent, arg)
        elif action == "checkpoint":
            reason = arg or "Manual terminal snapshot"
            rec = agent.create_checkpoint(reason)
            print(f"\033[92m[+] Checkpoint created:\033[0m {rec.get('checkpoint_id')} ({rec.get('reason')})")
        elif action == "timeline":
            run_timeline_command(agent)
        elif action == "status":
            run_status_command(agent)
        elif action == "card":
            out_file = arg or "briefing_card.svg"
            run_card_command(agent, out_file)
        elif action == "help":
            print("Available commands:")
            print("  scan               - Run atmospheric scan on watchlist")
            print("  synoptic [target]  - Inspect 11x11 synoptic radar & atmospheric tensor")
            print("  ask <text>         - Ask Bunker Radio a question (triggers multi-tool routing)")
            print("  checkpoint [msg]   - Snapshot Sprite Bunker Timeline checkpoint")
            print("  timeline           - View previous checkpoints and pressure transitions")
            print("  card [filename]    - Export standalone dark-mode SVG card")
            print("  status             - Verify zero secrets in env and view gateway audit log")
            print("  exit / quit        - Exit REPL")
        else:
            # Default to asking uncle if prompt looks like a question
            run_ask_command(agent, cmd_raw)


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint."""
    parser = argparse.ArgumentParser(
        prog="barometric-uncle-cli",
        description="Barometric Uncle Cyber-Bunker Terminal CLI",
    )
    parser.add_argument(
        "command",
        nargs="?",
        default="interactive",
        choices=["scan", "ask", "synoptic", "checkpoint", "timeline", "status", "card", "interactive"],
        help="Command to run (default: interactive)",
    )
    parser.add_argument("arg", nargs="?", default="", help="Argument for ask, checkpoint, card, or synoptic")
    parser.add_argument("--svg", default=None, help="Output path for SVG radar export (used with synoptic)")
    parser.add_argument("--mock", action="store_true", help="Force mock atmospheric & connector modes")
    parser.add_argument("--state-dir", default=None, help="Custom state directory for JSONL persistence")

    args = parser.parse_args(argv)

    config = GatewayConfig.from_env()
    if args.mock:
        config.mock_mode = True

    agent = BarometricUncleAgent(
        config=config,
        state_dir=Path(args.state_dir) if args.state_dir else None,
        mock_atmos=args.mock or bool(getattr(config, "mock_mode", False)),
    )

    if args.command == "interactive":
        interactive_repl(agent)
    elif args.command == "scan":
        run_scan_command(agent)
    elif args.command == "synoptic":
        run_synoptic_command(agent, args.arg or "denver", svg_out=args.svg)
    elif args.command == "ask":
        if not args.arg:
            print("Error: 'ask' command requires a question argument.", file=sys.stderr)
            return 1
        run_ask_command(agent, args.arg)
    elif args.command == "checkpoint":
        rec = agent.create_checkpoint(args.arg or "Manual CLI checkpoint")
        print(f"Created: {rec.get('checkpoint_id')} - {rec.get('reason')}")
    elif args.command == "timeline":
        run_timeline_command(agent)
    elif args.command == "status":
        run_status_command(agent)
    elif args.command == "card":
        run_card_command(agent, args.arg or "briefing_card.svg")

    return 0


if __name__ == "__main__":
    sys.exit(main())
