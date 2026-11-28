# Earth2Sprite (Barometric Uncle) — Autonomous Planetary Weather Co-Pilot

**Hacksgiving Submission** (`@flydotio` / Fly.io Sprites × NVIDIA Earth2Studio)

**Live Public Sprite Deployment**: [`https://earth2sprite-b5436.sprites.app`](https://earth2sprite-b5436.sprites.app) (Running on Fly.io Sprites in `zhane-daye` · Checkpoint `v82`)

![Earth2Sprite — 3D Globe & Docked AI Weather Co-Pilot](demo_media/hero_02_fullscreen_sidechat.png)

> *"The barometric pressure just dropped 6.4 hPa in six hours. Do not trust the cranberry sauce, and definitely do not take I-95."* — **Earth2Sprite / Barometric Uncle**

Earth2Sprite is a stateful, zero-secret AI weather & planetary physics co-pilot running inside a **Fly.io Sprite** microVM (`~12ms` warm responses). It pairs an interactive **3D WebGL Globe** and **Natural / Scientific AI Chat** with real-time **NVIDIA Earth2Studio** atmospheric diagnostics, **11×11 Synoptic Radar SVGs**, **Thermodynamic Soundings (0–12 km)**, one-click **2-Page PDF Research Dossiers**, and a **Live Zero-Secret Packet Inspector** — **with zero API keys stored in the Sprite environment**.

---

## Live Demo GIFs & Visual Showcase

### 1. Interactive 3D Globe + Fullscreen Docked AI Chat (`Natural` & `Scientific`)
![3D Globe and Docked AI Chat Demo](demo_media/demo_01_3d_globe_and_ai_chat.gif)

### 2. Synoptic Radar, Thermodynamic Sounding & 2-Page PDF Dossier
![Synoptic Radar and PDF Dossier Demo](demo_media/demo_02_synoptic_and_pdf_dossier.gif)

### 3. Architecture, Guided Tour & Zero-Secrets Gateway Proof
![Architecture, Guided Tour and Privacy Log Demo](demo_media/demo_03_architecture_tour_and_privacy.gif)

<details>
<summary>📸 View Full-Resolution Hero Screenshots (1440×900)</summary>

| Hero Overview & 3D Globe | Synoptic Radar & Telemetry Gauges | 2-Page PDF Research Dossier |
| :---: | :---: | :---: |
| ![Globe Overview](demo_media/hero_01_globe_overview.png) | ![Synoptic Radar](demo_media/hero_03_synoptic_radar.png) | ![PDF Dossier Modal](demo_media/hero_04_pdf_dossier_modal.png) |

</details>

---

## 900,000IQ Hacksgiving Features

### 1. Sprite-Native Bunker Timeline (`sprite checkpoint create` + `/api/timeline` + `/api/checkpoint`)
- **Automated & On-Demand MicroVM Snapshots**: Whenever an atmospheric scan triggers `checkpoint_recommended` (e.g., severe pressure drop or elevated risk), Barometric Uncle automatically creates a bunker checkpoint. Operators can also trigger manual snapshots from the dashboard or via `POST /api/checkpoint` (`{"reason": "..."}`).
- **Timeline & Diff Inspection**: `GET /api/timeline` returns the full checkpoint history alongside `diff_latest()` so you can track how risk scores and bunker conditions evolved between snapshots.
- **Native Fly.io Integration**: Pairs directly with `sprite checkpoint create` to freeze both the running Python process state and the agent's JSONL briefing history in seconds.

### 2. Shareable Dark-Mode SVG Telemetry Cards (`/api/card/latest.svg`, `/api/briefings/{index}/card.svg`)
- **Instant Social-Ready Visuals**: Every atmospheric briefing is rendered as a crisp, self-contained dark-mode SVG telemetry card (`image/svg+xml`) featuring the Turkey Brine Index, Commute Survival Odds, max risk score, and Weird Uncle's latest omen.
- **Endpoints**:
  - `GET /api/card/latest.svg` — Returns the latest briefing card (auto-runs a scan if history is empty).
  - `GET /api/briefings/{index}/card.svg` — Returns the SVG card for any historical briefing by index.
- **Dashboard Integration**: Embedded live preview (`<img id="cardPreview" src="/api/card/latest.svg" />`), one-click **Download SVG Card**, and a **Copy `@flydotio` Post** button.

### 3. 6-Tool Bunker Radio Router (`/api/ask`)
Ask Barometric Uncle anything over **Bunker Radio** and watch the agentic router dispatch real tools before synthesizing its reply, surfacing `tools_used` badges directly under each answer:
1. `scan_location` — Runs a live Earth2Studio atmospheric risk scan for a requested city or coordinates.
2. `compare_locations` — Runs a side-by-side atmospheric comparison across multiple holiday travel destinations.
3. `check_github_activity` — Inspects recent repository activity and open issues through the zero-secret GitHub Connector.
4. `file_github_advisory` — Files a formatted weather advisory issue to the configured GitHub repository via the Sprites Connector Gateway.
5. `create_bunker_checkpoint` — Captures an immediate Bunker Timeline snapshot with a custom reason.
6. `synoptic_analysis` — Analyzes 11x11 synoptic tensor grids, 2D pressure gradients, wind divergence, thermal advection, Front Range Chinook windstorm indexes, and high-altitude water vaporization boiling points.

### 4. Earth2Studio 11x11 Synoptic Radar & Mountain Wave Physics (`/api/synoptic.svg`, `/api/synoptic/data`, `synoptic` CLI)
- **2D Kinematic & Thermodynamic Tensor Diagnostics**: Resolves 0.25-degree GFS spatial arrays around monitored locations to calculate horizontal pressure gradient magnitude ($\text{hPa}/100\text{km}$), 2D wind divergence ($\nabla \cdot \vec{V}$ in $10^{-5}\text{ s}^{-1}$), and thermal advection ($-\vec{V} \cdot \nabla T$ in $^\circ\text{C}/\text{hr}$).
- **High-Altitude Cavitation & Boiling Point Depression**: Uses the empirical Antoine equation to model altitude-depressed water boiling points ($94.9^\circ\text{C}$ in Denver at $840\text{ hPa}$, $89.9^\circ\text{C}$ at $3,000\text{m}$) and outdoor turkey deep-fryer cavitation/boilover risk.
- **Chinook Downslope Windstorm Dynamics**: Evaluates cross-barrier westerly momentum flux ($u > 0$) crossing the Continental Divide with leeward Front Range pressure gradient tightening.
- **Marching Squares Isobar Contours**: Renders real-time vector isobar contours, directional wind vectors, and temperature heatmaps directly into self-contained SVGs.
- **In-Memory Physics Cache**: Thread-safe caching with TTL prevents redundant AWS S3 byte-range fetches across concurrent radar queries.

### 5. Live Zero-Secret Packet Inspector (`AUTH HEADER: NONE`) + SSE (`/api/stream`)
- **Cryptographic-Grade Transparency**: Every outbound call to `https://api.sprites.dev/v1/gateway/...` is logged and displayed in the **Live Zero-Secret Packet Inspector** with an explicit **`AUTH HEADER: NONE`** badge (`auth_headers_sent: false`), proving credentials are injected exclusively at the Fly.io Sprites Connector edge.
- **Real-Time SSE Feed**: `GET /api/stream` provides a Server-Sent Events (`text/event-stream`) feed that pushes live status, telemetry, and packet inspection updates to the dashboard without polling.

---

## Architecture Overview

```text
+-----------------------------------------------------------------------+
|  Fly.io Sprite MicroVM ("barometric-uncle")                           |
|                                                                       |
|  +---------------------------+     +-------------------------------+  |
|  | Earth2Studio CPU Engine   |     | Barometric Uncle Agent Core   |  |
|  | (hacksgiving_agent/       | --> | (hacksgiving_agent/agent.py)  |  |
|  |  atmos.py + synoptic.py)  |     | - 6-Tool Bunker Radio Router  |  |
|  | - GFS / GFS_FX + xarray   |     |   (hacksgiving_agent/tools.py)|  |
|  | - 11x11 synoptic tensors  |     | - Bunker Timeline Checkpoints |  |
|  | - Bomb Cyclone & Chinook  |     |   (timeline.py + JSONL state) |  |
|  +---------------------------+     +---------------+---------------+  |
|                                                    |                  |
|  +---------------------------+                     v                  |
|  | Live Bunker Dashboard     |     +-------------------------------+  |
|  | (hacksgiving_agent/       | <-- | Zero-Secret Connector Client  |  |
|  |  server.py on :8080)      |     | (hacksgiving_agent/           |  |
|  | - Packet Inspector        |     |  connectors.py)               |  |
|  |   (AUTH HEADER: NONE)     |     | - ZERO Authorization headers  |  |
|  | - SVG Cards (cards.py)    |     +---------------+---------------+  |
|  | - SSE (/api/stream)       |                     |                  |
|  +---------------------------+                     |                  |
+----------------------------------------------------|------------------+
                                                     |
                 https://api.sprites.dev/v1/gateway  | (Credentials injected
                 (Fly.io Sprites Connector Gateway)  |  at the edge)
                 +-----------------------------------+
                 |                                   |
                 v                                   v
     +-----------------------+           +-----------------------+
     | OpenRouter / Ollama   |           | GitHub REST API       |
     | Cloud LLM             |           | (Advisory Issues)     |
     +-----------------------+           +-----------------------+
```

### API Surface Summary

| Endpoint | Method | Description |
| --- | --- | --- |
| `/` | `GET` | Live Dark-Mode Bunker Dashboard (Packet Inspector, SVG Card Preview, Timeline, Bunker Radio) |
| `/api/status` | `GET` | Agent health, latest briefing, audit log, and `verify_zero_secrets_in_env()` proof |
| `/api/scan` | `POST` | Run an Earth2Studio atmospheric scan and generate a Weird Uncle briefing |
| `/api/ask` | `POST` | Query Bunker Radio via the 6-Tool Router (returns `answer` + `tools_used`) |
| `/api/synoptic.svg` | `GET` | Self-contained 760x500 dark-mode SVG weather radar map with isobars & wind vectors |
| `/api/synoptic/data` | `GET` | 11x11 synoptic spatial grid JSON, 2D pressure gradient, thermal advection, Chinook index |
| `/api/timeline` | `GET` | List Bunker Timeline checkpoints and latest risk diff (`diff_latest()`) |
| `/api/checkpoint` | `POST` | Create an on-demand Bunker Timeline checkpoint (`{"reason": "..."}`) |
| `/api/card/latest.svg` | `GET` | Shareable dark-mode SVG telemetry card for the latest briefing |
| `/api/briefings/{index}/card.svg` | `GET` | Shareable dark-mode SVG telemetry card for a specific historical briefing |
| `/api/stream` | `GET` | Server-Sent Events (`text/event-stream`) live bunker telemetry stream |

---

## Zero-Secret Sprites Connector Setup (Fly.io Dashboard)

Before running in live mode on a Sprite, configure your Connectors in the Fly.io / Sprites Dashboard:

1. **OpenRouter (or Ollama Cloud) Connector**:
   - In the Fly.io Dashboard, navigate to **Sprites -> Connectors -> Add Connector**.
   - Select **OpenRouter** (or **Ollama Cloud**), authorize/paste your key **in the Dashboard vault** (never inside the Sprite), and copy the **Connection ID**.
2. **GitHub Connector**:
   - Add a **GitHub** Connector in the Dashboard with `repo` / `issues:write` scope, and copy its **Connection ID**.
3. **Configure the Sprite environment** (non-secret IDs only):
   ```bash
   export SPRITES_GATEWAY_BASE="https://api.sprites.dev/v1/gateway"
   export BAROMETRIC_LLM_PROVIDER="openrouter"          # or "ollama"
   export BAROMETRIC_LLM_CONNECTION_ID="<your-llm-conn-id>"
   export BAROMETRIC_LLM_MODEL="anthropic/claude-sonnet-4"
   export BAROMETRIC_GITHUB_CONNECTION_ID="<your-gh-conn-id>"
   export BAROMETRIC_GITHUB_REPO="<owner>/<repo>"
   ```
   Notice that **zero secrets** are present in `os.environ` — the dashboard's **Zero-Secret Env Proof** badge verifies this at runtime via `verify_zero_secrets_in_env()`.

---

## Local Mock-Mode Quickstart

Run the entire stack locally without network calls or Fly.io credentials:

```bash
# From the repository root
uv run pytest hacksgiving_agent/tests -v

# Start the Barometric Bunker dashboard in mock mode on http://127.0.0.1:8080
$env:BAROMETRIC_MOCK_MODE="true"   # PowerShell (or: export BAROMETRIC_MOCK_MODE=true)
uv run python -m hacksgiving_agent.server
```

Or install as a standalone package:

```bash
uv pip install -e ./hacksgiving_agent
uv run barometric-uncle
```

Then open [http://localhost:8080](http://localhost:8080) to view the **Barometric Bunker** dashboard.

### Cyber-Bunker Interactive Terminal CLI (`barometric-cli`)

For hackers sshing or using `sprite console`:

```bash
# Run standalone interactive REPL
python -m hacksgiving_agent.cli --mock

# Or run one-off CLI commands
python -m hacksgiving_agent.cli scan --mock
python -m hacksgiving_agent.cli ask "compare my cities for turkey deep frying" --mock
python -m hacksgiving_agent.cli checkpoint "Pre-storm bunker lock" --mock
python -m hacksgiving_agent.cli timeline --mock
python -m hacksgiving_agent.cli card my_card.svg --mock
python -m hacksgiving_agent.cli status --mock
```

---

## Fly.io Sprite Deployment Guide

### Option A: Automated PowerShell Deploy (`deploy_sprite.ps1`)

```powershell
.\hacksgiving_agent\scripts\deploy_sprite.ps1 -SpriteName barometric-uncle
```

Pass `-MockMode` to test on a Sprite before wiring live Connectors, or `-SkipCheckpoint` to skip the automatic snapshot.

### Option B: Manual `sprite.exe` Workflow

```powershell
sprite create barometric-uncle
sprite use barometric-uncle
sprite file push -s barometric-uncle -r -p ./hacksgiving_agent /srv/barometric-uncle/hacksgiving_agent
sprite exec -s barometric-uncle --no-stdin --dir /srv/barometric-uncle -- bash -lc "./hacksgiving_agent/scripts/start_on_sprite.sh"
sprite checkpoint create -s barometric-uncle --comment "Barometric Uncle live"
sprite url -s barometric-uncle
```

---

## 60-Second Video Demo Script for `@flydotio`

- **0:00 – 0:08 (Hook & Zero-Secret Proof)**: Open the **Barometric Bunker** dark-mode dashboard on `:8080` connected via SSE (`/api/stream`). Point to the green **Zero-Secret Env Proof** badge — `os.environ` contains **0** API keys (`OPENROUTER_API_KEY`, `OLLAMA_API_KEY`, `GITHUB_TOKEN` are all absent).
- **0:08 – 0:20 (Earth2Studio Scan + Live Packet Inspector)**: Click **"Run Atmospheric Scan"**. Show **NVIDIA Earth2Studio** pulling GFS surface temperature, 10m winds, MSL pressure, and precipitation on CPU to compute the **Turkey Brine Index** and **Bomb Cyclone Watch**. Highlight the **Live Zero-Secret Packet Inspector** showing the outbound `https://api.sprites.dev/v1/gateway/...` call with **`AUTH HEADER: NONE`**.
- **0:20 – 0:36 (6-Tool Bunker Radio Router)**: In **Bunker Radio**, ask: *"Compare Chicago and Boston weather, check Chinook gusts in Denver, and file an advisory if it's severe."* Show the `tools_used` badges (`compare_locations`, `synoptic_analysis`, `file_github_advisory`) firing live with zero tokens in the microVM.
- **0:36 – 0:48 (Shareable Dark-Mode SVG Telemetry Card)**: Scroll to the embedded **SVG Telemetry Card** (`/api/card/latest.svg`), click **Download SVG Card**, and click **Copy `@flydotio` Post** to show instant social-ready output.
- **0:48 – 1:00 (Sprite-Native Bunker Timeline)**: Click **"Snapshot Bunker Checkpoint"** (`POST /api/checkpoint`) to show the new entry & diff in `/api/timeline`, then flash `sprite checkpoint create -s barometric-uncle` in the terminal to freeze the entire Sprite microVM in one command.

---

## Ready-to-Post Social Copy (`@flydotio` / Hacksgiving 2026)

### X / Twitter & Bluesky (Short)
> Built **Barometric Uncle** for #Hacksgiving on `@flydotio` Sprites!
>
> A stateful, zero-secret weather survival agent powered by NVIDIA Earth2Studio (CPU GFS) inside a Sprite microVM:
> - Live Packet Inspector proving `AUTH HEADER: NONE` via Sprites Connectors
> - 6-Tool Bunker Radio Router (scan, compare, synoptic radar, GitHub advisories, checkpoints)
> - Sprite-Native Bunker Timeline (`sprite checkpoint create` + `/api/timeline`)
> - Shareable dark-mode SVG Telemetry Cards (`/api/card/latest.svg`)
>
> Zero API keys in `os.environ`. Full Thanksgiving chaos.

### LinkedIn / Dev Post (Longer)
> For **Hacksgiving 2026**, I built **Barometric Uncle** — a stateful, zero-secret AI atmospheric risk agent running on **Fly.io Sprites** and powered by **NVIDIA Earth2Studio** on CPU.
>
> Instead of stuffing `OPENROUTER_API_KEY` or `GITHUB_TOKEN` into environment variables, every outbound LLM and GitHub call routes through the **Fly.io Sprites Connector Gateway** (`api.sprites.dev/v1/gateway/...`) with **`AUTH HEADER: NONE`**, verified live in the dashboard's **Zero-Secret Packet Inspector** and streamed over SSE (`/api/stream`).
>
> Highlights:
> - **Earth2Studio CPU Engine**: Computes 6h pressure drops, wind chill, Bomb Cyclone Watch, and a custom Turkey Brine Index from GFS forecasts.
> - **6-Tool Bunker Radio Router**: Dispatches `scan_location`, `compare_locations`, `check_github_activity`, `file_github_advisory`, `create_bunker_checkpoint`, and `synoptic_analysis` on demand.
> - **Sprite-Native Bunker Timeline**: Pairs `/api/timeline` and `/api/checkpoint` with `sprite checkpoint create` to snapshot agent state and JSONL history in seconds.
> - **Shareable SVG Telemetry Cards**: Instant dark-mode briefings at `/api/card/latest.svg` ready to share.
>
> Check out the demo and repo! `@flydotio` #Hacksgiving #Earth2Studio #FlyIO #AIAgents

---

## Build Metrics, Engineering Effort & Verification Summary

### 1. Timeline & Sprite Iterations
- **Development Span:** **~4 days** (early architecture subagents kicked off **Nov 24**, the `earth2sprite` Fly.io Sprite microVM was created **Nov 25 at 07:33 UTC**, and final production verification, demo media, and submission wrapped **Nov 28 at 03:25 MST**).
- **Sprite Checkpoints:** **82 microVM checkpoints** (`v1` → **`v82`**) iterating from the initial Earth2Studio + Sprites Connector backend to the full interactive 3D WebGL Earth2Sprite co-pilot.
- **Warm MicroVM Performance:** `~12 ms` warm response latency vs. `~25,000 ms` typical serverless cold starts.

### 2. Codebase Scale (`hacksgiving_agent/`)
- **Total Files:** **49 files** (`51` files changed in git, **19,981+ insertions** across commits `21faaff` and `e7b3b24`).
- **Python Implementation:** **30 Python files** totaling **18,307 lines of Python**, covering:
  - FastAPI + Three.js 3D WebGL dashboard & fullscreen docked side-chat (`server.py`)
  - Zero-secret Sprites Connector Gateway clients (`connectors.py`)
  - NVIDIA Earth2Studio atmospheric & 11×11 synoptic tensor diagnostics (`atmos.py`, `synoptic.py`, `synoptic_map.py`)
  - 2-Page ReportLab + Matplotlib PDF research dossier compiler & SVG soundings/reticles (`dossier.py`)
  - 6-Tool agentic router, case-insensitive geocoding, timeline snapshots & SVG cards (`tools.py`, `geocoding.py`, `timeline.py`, `cards.py`, `agent.py`, `cli.py`)
- **Frontend & Visual Assets:** Interactive guided tour (`static/tutorial.js`, `static/tutorial.css`), custom `static/architecture.svg`, 3D planetary textures (`earth_map`, `earth_bump`, `earth_clouds`, `earth_specular`), **3 animated demo GIFs**, and **4 full-res hero PNGs** (`demo_media/`).

### 3. Automated Testing, Multi-Agent QA & Responsive Verification
- **Automated Test Suite:** **14 test files** with **184 passing tests** (`pytest tests -q`) executed directly inside the `earth2sprite` Fly.io Sprite microVM.
- **Multi-Agent Engineering & QA:** **80+ subagent sessions** (Swarm workers, DeepCoder architects, and live Browser QA auditors) systematically auditing and resolving UI overlaps, text clipping, z-index stacking, PDF.js canvas loading, and tour spotlight synchronization.
- **4-Viewport Playwright Audit:** Verified `0 px` horizontal overflow (`scrollWidth <= innerWidth`) and clean interactive controls across **Desktop (`1440×900`)**, **Laptop (`1280×720`)**, **Tablet (`768×1024`)**, and **Mobile (`390×844`)**.
- **Zero-Secret Verification:** Confirmed `0` raw API keys or tokens in `os.environ` (`AUTH HEADER: NONE` on all `api.sprites.dev/v1/gateway` calls).
