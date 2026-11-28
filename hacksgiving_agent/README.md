# Earth2Sprite — Autonomous Planetary Weather Co-Pilot

**Hacksgiving Submission** (`@flydotio` / Fly.io Sprites × NVIDIA Earth2Studio)

**Live Public Sprite Deployment**: [`https://earth2sprite-b5436.sprites.app`](https://earth2sprite-b5436.sprites.app)

![Earth2Sprite — 3D Globe & Docked AI Weather Co-Pilot](demo_media/hero_02_fullscreen_sidechat.png)

**Earth2Sprite** is a stateful, zero-secret AI weather & planetary physics co-pilot running inside a **Fly.io Sprite** microVM (`~12 ms` warm responses). It pairs an interactive **3D WebGL Globe** and **Docked AI Chat (`Natural` & `Scientific` modes)** with real-time **NVIDIA Earth2Studio** atmospheric diagnostics, **11×11 Synoptic Weather Maps**, **Sky Temperature Profiles (0–12 km Soundings)**, one-click **2-Page PDF Research Dossiers**, and a **Privacy Check (Live Log)** — **with zero API keys stored in the Sprite environment**.

---

## Live Demo & Visual Showcase

### 1. Interactive 3D Globe + Fullscreen Docked AI Chat (`Natural` & `Scientific`)
![3D Globe and Docked AI Chat Demo](demo_media/demo_01_3d_globe_and_ai_chat.gif)

### 2. Synoptic Weather Map, Sounding & 2-Page PDF Dossier
![Synoptic Radar and PDF Dossier Demo](demo_media/demo_02_synoptic_and_pdf_dossier.gif)

### 3. Architecture, Guided Tour & Zero-Secret Privacy Log
![Architecture, Guided Tour and Privacy Log Demo](demo_media/demo_03_architecture_tour_and_privacy.gif)

<details>
<summary>📸 View Full-Resolution Hero Screenshots (1440×900)</summary>

| Hero Overview & 3D Globe | Synoptic Weather Map & Telemetry | 2-Page PDF Research Dossier |
| :---: | :---: | :---: |
| ![Globe Overview](demo_media/hero_01_globe_overview.png) | ![Synoptic Radar](demo_media/hero_03_synoptic_radar.png) | ![PDF Dossier Modal](demo_media/hero_04_pdf_dossier_modal.png) |

</details>

---

## Key Capabilities

### 1. 3D WebGL Globe & 6-Tool AI Weather Co-Pilot (`/api/ask`)
- **Interactive 3D Digital Twin**: Three.js WebGL globe with satellite Blue Marble textures, live cloud cover, coastlines, thermal shading, pressure rings, and instant city geocoding (`Find Place`).
- **Dual-Mode Docked Side-Chat**: Switch between **💬 Natural** (everyday travel & weather guidance) and **🔬 Scientific** (kinematic & thermodynamic telemetry) in fullscreen or side-panel mode.
- **6-Tool Agentic Router**: Dispatches real diagnostic tools and surfaces `tools_used` badges under every reply:
  1. `scan_location` — Live Earth2Studio atmospheric risk scan for any city or coordinates.
  2. `compare_locations` — Side-by-side atmospheric comparison across travel destinations.
  3. `synoptic_analysis` — 11×11 synoptic tensor diagnostics, pressure gradients, divergence, thermal advection, Chinook windstorms, and high-altitude boiling points.
  4. `check_github_activity` — Inspects repository activity and open issues via the zero-secret GitHub Connector.
  5. `file_github_advisory` — Files a formatted weather advisory issue to GitHub via the Sprites Connector Gateway.
  6. `create_bunker_checkpoint` — Captures an immediate Sprite Timeline snapshot with a custom reason.

### 2. NVIDIA Earth2Studio 11×11 Synoptic Weather Map & Soundings (`/api/synoptic.svg`, `/api/sounding.svg`)
- **2D Kinematic & Thermodynamic Tensors**: Resolves 0.25° GFS spatial arrays to compute horizontal pressure gradient magnitude ($\text{hPa}/100\text{km}$), 2D wind divergence ($\nabla \cdot \vec{V}$), relative vorticity, Rossby wave index, and thermal advection ($-\vec{V} \cdot \nabla T$).
- **High-Altitude Boiling Point Depression**: Models altitude-depressed water boiling points via the Antoine equation ($94.9^\circ\text{C}$ in Denver at $840\text{ hPa}$, $89.9^\circ\text{C}$ at $3,000\text{ m}$).
- **Chinook Downslope Windstorm Dynamics**: Evaluates cross-barrier westerly momentum flux ($u > 0$) across the Continental Divide with leeward Front Range pressure gradient tightening.
- **Vector SVG Rendering & Caching**: Marching squares isobar contours, wind vectors, temperature heatmaps, 0–12 km Sky Temperature Profiles, and Satellite Pinpoint reticles backed by a thread-safe TTL cache.

### 3. 2-Page PDF Research Dossiers & Shareable SVG Cards (`/api/dossier.pdf`, `/api/card/latest.svg`)
- **In-Page PDF.js Dossier Viewer**: Compiles a 2-page ReportLab + Matplotlib publication-grade PDF report with zoom, fit-width/page, fullscreen modal, and download controls.
- **Dark-Mode SVG Telemetry Cards**: Self-contained `image/svg+xml` cards summarizing atmospheric risk, thermal/wind telemetry, and active advisories (`/api/card/latest.svg`, `/api/briefings/{index}/card.svg`).

### 4. Sprite-Native Saved Snapshots (`sprite checkpoint create` + `/api/timeline`)
- **Automated & On-Demand MicroVM Snapshots**: Automatically checkpoints whenever an atmospheric scan triggers `checkpoint_recommended`, or on demand via `POST /api/checkpoint` (**Saved Snapshots**).
- **State Diff Inspection**: `GET /api/timeline` returns checkpoint history alongside `diff_latest()` to track how risk scores and atmospheric conditions evolved between snapshots.

### 5. Privacy Check (Live Log) (`AUTH HEADER: NONE`) + Live SSE (`/api/stream`)
- **Edge-Injected Credentials**: Every outbound request to `https://api.sprites.dev/v1/gateway/...` is logged in the **Privacy Check (Live Log)** with an explicit **`AUTH HEADER: NONE`** badge (`auth_headers_sent: false`), proving credentials are injected exclusively at the Fly.io Sprites Connector edge.
- **Real-Time SSE Telemetry**: `GET /api/stream` pushes live status, telemetry, and packet inspection updates over `text/event-stream`.

---

## Architecture & API Surface

![Earth2Sprite Architecture](static/architecture.svg)

```mermaid
flowchart LR
  subgraph Sprite["Fly.io Sprite MicroVM (earth2sprite · :8080)"]
    E2S["Earth2Studio CPU Engine<br/>(atmos.py + synoptic.py)"] --> Agent["Earth2Sprite Agent Core<br/>(agent.py + tools.py)"]
    Agent --> Conn["Zero-Secret Connector Client<br/>(connectors.py · AUTH HEADER: NONE)"]
    Agent --> UI["3D WebGL Dashboard & Chat<br/>(server.py + PDF.js + SSE)"]
  end
  Conn -->|"https://api.sprites.dev/v1/gateway<br/>(Edge-Injected Credentials)"| LLM["OpenRouter / Ollama Cloud LLM"]
  Conn -->|"https://api.sprites.dev/v1/gateway"| GH["GitHub REST API (Advisories)"]
```

### Key Endpoints

| Endpoint | Method | Description |
| --- | --- | --- |
| `/` | `GET` | Live 3D Globe Dashboard, Docked AI Chat, Artifact Suite, Privacy Check & Guided Tour |
| `/api/status` | `GET` | Agent health, latest briefing, audit log, and `verify_zero_secrets_in_env()` proof |
| `/api/scan` | `POST` | Run an Earth2Studio atmospheric scan across Saved Places |
| `/api/ask` | `POST` | Query the 6-Tool AI Router (`Natural` or `Scientific` mode, returns `answer` + `tools_used`) |
| `/api/synoptic.svg` | `GET` | 11×11 dark-mode SVG Synoptic Weather Map with isobars & wind vectors |
| `/api/sounding.svg` | `GET` | 0–12 km vertical Sky Temperature Profile (Sounding) SVG |
| `/api/reticle.svg` | `GET` | Geodetic Satellite Pinpoint & hypsometric elevation telemetry SVG |
| `/api/synoptic/data` | `GET` | Raw 11×11 synoptic tensor JSON (pressure gradient, advection, vorticity, Chinook index) |
| `/api/dossier.pdf` | `GET` | Compiled 2-page ReportLab + Matplotlib PDF Research Dossier |
| `/api/timeline` | `GET` | List Saved Snapshots and latest risk diff (`diff_latest()`) |
| `/api/checkpoint` | `POST` | Create an on-demand Saved Snapshot (`{"reason": "..."}`) |
| `/api/card/latest.svg` | `GET` | Shareable dark-mode SVG telemetry card for the latest briefing |
| `/api/stream` | `GET` | Server-Sent Events (`text/event-stream`) live telemetry stream |

---

## Zero-Secret Sprites Connector Setup

Before running in live mode on a Fly.io Sprite, configure Connectors in the Fly.io Dashboard:

1. **OpenRouter (or Ollama Cloud) Connector**: Navigate to **Sprites → Connectors → Add Connector**, authorize your key in the Dashboard vault, and copy the **Connection ID**.
2. **GitHub Connector**: Add a **GitHub** Connector with `repo` / `issues:write` scope and copy its **Connection ID**.
3. **Configure the Sprite environment** (non-secret IDs only):
   ```bash
   export SPRITES_GATEWAY_BASE="https://api.sprites.dev/v1/gateway"
   export BAROMETRIC_LLM_PROVIDER="openrouter"          # or "ollama"
   export BAROMETRIC_LLM_CONNECTION_ID="<your-llm-conn-id>"
   export BAROMETRIC_LLM_MODEL="anthropic/claude-sonnet-4"
   export BAROMETRIC_GITHUB_CONNECTION_ID="<your-gh-conn-id>"
   export BAROMETRIC_GITHUB_REPO="<owner>/<repo>"
   ```
   Zero secrets are stored in `os.environ` — verified at runtime via `verify_zero_secrets_in_env()`.

---

## Local Quickstart & CLI

Run the entire stack locally in deterministic mock mode without network calls or Fly.io credentials:

```bash
# Run the test suite (from repository root)
python -m pytest hacksgiving_agent/tests -q

# Start the Earth2Sprite dashboard in mock mode on http://localhost:8080
$env:BAROMETRIC_MOCK_MODE="true"   # PowerShell (or: export BAROMETRIC_MOCK_MODE=true)
python -m hacksgiving_agent.server
```

Or install as a package and use the interactive terminal CLI (`barometric-cli`):

```bash
pip install -e ./hacksgiving_agent
python -m hacksgiving_agent.cli --mock
python -m hacksgiving_agent.cli scan --mock
python -m hacksgiving_agent.cli ask "compare Tokyo and Denver for travel" --mock
```

---

## Fly.io Sprite Deployment

### Option A: Automated PowerShell Deploy (`deploy_sprite.ps1`)
```powershell
.\hacksgiving_agent\scripts\deploy_sprite.ps1 -SpriteName earth2sprite
```
Pass `-MockMode` to test on a Sprite before wiring live Connectors, or `-SkipCheckpoint` to skip the automatic snapshot.

### Option B: Manual `sprite.exe` Workflow
```powershell
sprite create earth2sprite
sprite use earth2sprite
sprite file push -s earth2sprite -r -p ./hacksgiving_agent /home/sprite/app/hacksgiving_agent
sprite exec -s earth2sprite --no-stdin --dir /home/sprite/app -- bash -lc "./hacksgiving_agent/scripts/start_on_sprite.sh"
sprite checkpoint create -s earth2sprite --comment "Earth2Sprite live"
sprite url -s earth2sprite
```

---

## Verification & Performance

- **Automated Test Suite**: **184 passing tests** across **14 test files** (`python -m pytest hacksgiving_agent/tests -q`), covering atmospheric physics, 11×11 synoptic tensors, vorticity/Rossby calculations, PDF dossier generation, zero-secret connector headers, timeline diffs, and guided tour integration.
- **Warm MicroVM Latency**: `~12 ms` warm response latency on Fly.io Sprites vs. `~25,000 ms` typical serverless cold starts.
- **Zero-Secret Guarantee**: `0` raw API keys or tokens in `os.environ` (`AUTH HEADER: NONE` on all `api.sprites.dev/v1/gateway` calls).
- **Responsive UI Verification**: Verified `0 px` horizontal overflow (`scrollWidth <= innerWidth`) and clean interactive controls across Desktop (`1440×900`), Laptop (`1280×720`), Tablet (`768×1024`), and Mobile (`390×844`).
