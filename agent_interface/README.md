# Scientific Image Analysis Lab: deployment on another DGX Spark

This directory contains the cuPhoton pipeline dashboard, Hermes chat interface,
12 MCP tools, model selector, and live GPU telemetry. Run the setup commands
on the target Spark as the Linux user who will own the services.

This guide documents the current integration. It does not install GPU drivers,
Hermes, model weights, or a model-serving runtime automatically. It is based on
the deployed Darknight system and source inspection; a clean installation on a
second Spark has not yet been validated.

## Architecture

Researcher → dashboard → Hermes → local model → cuPhoton MCP tools → experiment.

| Component | Spark address | Purpose |
| --- | --- | --- |
| Dashboard | 127.0.0.1:8765 | Main page, Hermes, GPU telemetry |
| Model endpoint | 127.0.0.1:8000/v1 | OpenAI-compatible server with tool calling |
| Optional public gateway | 127.0.0.1:8766 | Password-protected reverse proxy |

Pages are /, /hermes, and /gpu. The dashboard binds to loopback. Use SSH
forwarding for private access or the authenticated gateway for public access.

## 1. Prepare the target Spark

Required:

- Linux ARM64, working NVIDIA driver, CUDA 13 development toolkit, nvidia-smi.
- Git, uv, a C/C++ build toolchain, and thread-safe CFITSIO development files.
- Nous Research Hermes Agent installed and configured for a local custom model.
- A Spark-compatible serving runtime and downloaded model checkpoint supporting
  tool calling. Validate the runtime independently before connecting the dashboard.
- A working user systemd session and sufficient memory/storage for the model.

The application currently expects these locations:

| Location | Required content |
| --- | --- |
| ~/.hermes/hermes-agent/ | Hermes source installation |
| ~/.hermes/hermes-agent/venv/bin/python | Hermes Python environment |
| ~/.hermes/config.yaml | Existing valid Hermes configuration |
| ~/Desktop/build-a-claw/config.json | Local model catalog |
| REPOSITORY/.venv/bin/python | cuPhoton and MCP environment |

Install Hermes using its upstream installation instructions. If its paths differ,
adapt chat_jobs.py and hermes_stream.py. The streaming adapter uses Hermes's
internal cli._configure_quiet_agent and streaming/tool callbacks; verify them
when upgrading Hermes. The CLI must support chat, --quiet, --oneshot, --toolsets,
--max-turns, and --query.

## 2. Install cuPhoton and dashboard dependencies

Example location; keep the repository here after creating services:

~~~bash
mkdir -p "$HOME/Applications"
git clone https://github.com/patelmiteshn/cuPhoton.git "$HOME/Applications/cuPhoton"
cd "$HOME/Applications/cuPhoton"
export PHOTON_ROOT="$PWD"

nvidia-smi
nvcc --version
uv sync --locked --extra gpu --extra viz
uv pip install --python .venv/bin/python 'mcp>=1.11,<2' PyYAML
~~~

Build xDR following [the native build requirements](../docs/components/xdr.md).
It requires CUDA headers and a **thread-safe CFITSIO** installation. If using
a custom CFITSIO prefix:

~~~bash
# Replace this with your actual CFITSIO installation prefix.
export CUPHOTON_XDR_CFITSIO_ROOT="$HOME/local/cfitsio"
bash src/cuphoton/xdr/src/build.sh
~~~

Do not use a nonexistent example prefix. For a system installation, follow the
discovery instructions in the xDR guide.

~~~bash
.venv/bin/python -c 'import cupy as cp; import mcp, yaml; from cuphoton.xdr import batch_to_device; print(cp.cuda.runtime.getDeviceCount())'
~~~

A later uv sync may remove the additional MCP/PyYAML packages; reinstall them
after syncing. These dashboard dependencies are not added to cuPhoton's lockfile.

## 3. Configure model serving

The model controller reads ~/Desktop/build-a-claw/config.json. This path is
currently fixed in model_control.py and start_model.py. You can create the
directory/catalog yourself; the build-a-claw project is not otherwise required.

The catalog must contain a models object. Supported keys are gemma, qwen, and
nemotron. Only enabled entries with existing weight directories are displayed.

The following is a **schema template**, not a complete model launch recipe:

~~~json
{
  "models": {
    "gemma": {
      "enabled": true,
      "model_id": "YOUR_EXACT_SERVED_MODEL_ID",
      "path": "/ABSOLUTE/PATH/TO/WEIGHTS",
      "context_window": 32768,
      "argv": [
        "/ABSOLUTE/PATH/TO/vllm",
        "serve", "{model_path}",
        "--host", "127.0.0.1",
        "--port", "8000",
        "--served-model-name", "{model_id}",
        "--max-model-len", "32768"
      ],
      "env": {}
    }
  }
}
~~~

Replace all placeholders. Add the checkpoint's required architecture,
quantization, reasoning, and tool-parser flags to argv using a launch command
you have validated on that Spark. argv[0] must be an executable absolute path.
Supported substitutions are {kit_dir}, {model_path}, and {model_id}. Relative
weight paths resolve against ~/Desktop/build-a-claw; env adds environment values.

The original deployment used:
- Gemma: unsloth/gemma-4-26B-A4B-it-NVFP4
- Qwen: nvidia/Qwen3.6-35B-A3B-NVFP4
- Nemotron: nvidia/Nemotron-3-Nano-Omni-30B-A3B-Reasoning-NVFP4

Availability depends on your runtime/checkpoint combination. A generic vLLM
installation is not guaranteed to support these checkpoints on ARM64/GB10.
For other families, change the supported keys/labels in model_control.py and
start_model.py.

Optional agent_interface/models.extra.json contains the same model entries
without the outer models object. register_nemotron.py only discovers already
cached weights and assumes runtime/restored/vllm/bin/vllm under the kit directory.
Inspect/adapt it before use on another Spark; it does not download weights.

## 4. Configure Hermes and create the dashboard service

In your existing ~/.hermes/config.yaml, set a model block matching the catalog.
Preserve other settings you need:

~~~yaml
model:
  default: YOUR_EXACT_SERVED_MODEL_ID
  provider: custom
  base_url: http://127.0.0.1:8000/v1
  api_mode: chat_completions
  context_length: 32768
  max_tokens: 4096
~~~

The ID must exactly match /v1/models, and context settings must fit the server.

From the repository root:

~~~bash
.venv/bin/python agent_interface/configure_spark.py
~~~

This backs up the main Hermes configuration, registers all 12 tools, creates
agent_interface/hermes-profile/config.yaml, and enables cuphoton-dashboard.
It does not install Hermes or start the model.

**Update the generated service PATH for your account.** The installer currently
includes /home/nvidia/.local/bin. Run:

~~~bash
systemctl --user edit cuphoton-dashboard
~~~

Add the following with your actual username and CUDA location:

~~~ini
[Service]
Environment="PATH=/home/YOUR_USER/.local/bin:/usr/local/cuda/bin:/usr/local/bin:/usr/bin:/bin"
~~~

Add any native-library runtime environment your build requires to this override.

~~~bash
systemctl --user daemon-reload
systemctl --user restart cuphoton-dashboard
systemctl --user status cuphoton-dashboard --no-pager
~~~

Start the model with its explicit catalog key (replace gemma if needed):

~~~bash
systemd-run --user --unit=cuphoton-model --collect   "$PHOTON_ROOT/.venv/bin/python"   "$PHOTON_ROOT/agent_interface/start_model.py" gemma
~~~

Do not launch a duplicate server on port 8000. Loading can take several minutes.

~~~bash
journalctl --user -u cuphoton-model -n 80 --no-pager
curl -fsS http://127.0.0.1:8000/v1/models
curl -fsS http://127.0.0.1:8765/api/models
~~~

The dashboard should report ready: true. Its **Apply model** control can also
start or switch the model service.

## 5. Open the dashboard from your laptop

Run on your laptop, using the target Spark's username and address:

~~~bash
ssh -N -L 8765:127.0.0.1:8765 YOUR_USER@SPARK_ADDRESS
~~~

Keep the tunnel open and visit:
- http://localhost:8765/ — main dashboard
- http://localhost:8765/hermes — standalone chat
- http://localhost:8765/gpu — GPU monitoring

If port 8765 is occupied locally, forward 8876:127.0.0.1:8765 and browse port
8876. Do not expose port 8765 directly to the internet: its API has no login.

## 6. Verify the installation

From the repository root on Spark:

~~~bash
curl -fsS http://127.0.0.1:8765/api/health
curl -fsS http://127.0.0.1:8765/api/gpu
cd agent_interface
../.venv/bin/python -m unittest test_model_control test_imaging_tools -v
~~~

Then:
1. Run the matched experiment (sigma 0.65) and wait for completion.
2. Confirm backend receipts, measurements, and four diagnostic figures.
3. Ask Hermes: "List my completed runs and explain the latest residual fraction."
4. Ask: "Use make_scene with moving=[120,108,14,2.1], render a labeled panel,
   and give me its image link."
5. Confirm tool progress, final output, and a working image link.
6. Check GPU dials and the compute/graphics process details.

## 7. Optional public HTTPS access

Use the authenticated gateway on port 8766, never a public tunnel directly
to port 8765. Generate a fresh password on each Spark:

~~~bash
python3 - <<'PYSETUP'
from pathlib import Path
import secrets
p = Path.home()/'.config/cuphoton-public.env'
p.parent.mkdir(parents=True, exist_ok=True)
with p.open('x') as f:
    p.chmod(0o600)
    f.write('PHOTON_PUBLIC_PASSWORD='+secrets.token_urlsafe(24)+'\n')
print('Password saved to', p)
PYSETUP
~~~

This refuses to overwrite an existing password. The username is researcher.
Read the password locally from that file; do not put it in source control.

Create ~/.config/systemd/user/cuphoton-public.service with your repository path:

~~~ini
[Unit]
Description=Authenticated cuPhoton public gateway
After=cuphoton-dashboard.service

[Service]
EnvironmentFile=%h/.config/cuphoton-public.env
ExecStart=/usr/bin/python3 /ABSOLUTE/PATH/cuPhoton/agent_interface/public_server.py
Restart=on-failure

[Install]
WantedBy=default.target
~~~

Install the official ARM64 cloudflared executable at ~/.local/bin/cloudflared,
verifying its published release checksum. Create
~/.config/systemd/user/cuphoton-tunnel.service:

~~~ini
[Unit]
Description=cuPhoton public HTTPS tunnel
After=cuphoton-public.service
Requires=cuphoton-public.service

[Service]
ExecStart=%h/.local/bin/cloudflared tunnel --no-autoupdate --url http://127.0.0.1:8766
Restart=on-failure
RestartSec=5

[Install]
WantedBy=default.target
~~~

~~~bash
systemctl --user daemon-reload
systemctl --user enable --now cuphoton-public cuphoton-tunnel
journalctl --user -u cuphoton-tunnel -n 80 --no-pager
~~~

Open the printed HTTPS address with /, /hermes, or /gpu. Check that requests
without credentials return HTTP 401 and authenticated pages work. The shared
login grants control of experiments and model selection.

Quick Tunnel addresses change after restart and require Spark to remain online.
For a stable address, configure a named tunnel with your domain.
Restarting the gateway stops its dependent tunnel; start cuphoton-tunnel again
and read the new URL.

## 8. Restart, update, and reboot

~~~bash
# Restart the app without restarting the gateway or public tunnel.
systemctl --user restart cuphoton-dashboard

# Inspect logs.
journalctl --user -u cuphoton-dashboard -n 100 --no-pager
journalctl --user -u cuphoton-model -n 100 --no-pager

# Disable public access.
systemctl --user disable --now cuphoton-tunnel
~~~

Wait for experiments, chats, and model switches to finish before restarting.
Chat history is in memory and clears on restart. Reports/artifacts persist.

For enabled user services to keep running after logout, an administrator can run:

~~~bash
sudo loginctl enable-linger "$USER"
~~~

The model service created by systemd-run is transient and does not survive
reboot. After reboot, use Apply model or repeat the explicit model-start command
from step 4. A persistent model startup service requires separate provisioning
and validation with the dashboard's model-switching workflow.

Before updating, back up configuration and run data and preserve local edits.
Use git pull --ff-only on a clean checkout. Rebuild shared UI assets after edits:

~~~bash
python3 agent_interface/dashboard/build_theme.py
~~~

HTML changes are served directly; Python changes require a service restart.
If moving the repository, update service paths and both Hermes MCP configurations.
Some display labels still mention Darknight; customize these for the new host.

## 9. Troubleshooting

| Symptom | Check |
| --- | --- |
| Dashboard fails to start | Journal, Python dependencies, model catalog, Hermes profile |
| Empty model list | Supported catalog key, enabled flag, existing weight path |
| Model offline | Port 8000, exact model ID, model journal and runtime flags |
| Switch interrupted by restart | Reapply the intended model |
| Hermes fails | Installation paths, CLI flags, callback compatibility, chat-runs/*.error.log |
| Missing MCP tools | Both Hermes profiles, MCP Python path and include list |
| xDR import/build failure | CUDA headers and thread-safe CFITSIO; see xDR guide |
| Total GPU memory unavailable | Expected on GB10; use labeled process allocations/shared RAM |
| Public link stopped working | Tunnel status and most recent URL |

## 10. Code map and data

| File | Purpose |
| --- | --- |
| server.py, worker.py | Dashboard API, scheduler and notebook execution |
| chat_jobs.py, hermes_stream.py | Hermes subprocess and streaming callbacks |
| mcp_server.py, imaging_tools.py | 12 tools and artifact-based helper adapters |
| model_control.py, start_model.py | Model readiness, catalog and switching |
| gpu_monitor.py | GPU/system measurements and process allocation telemetry |
| public_server.py | Authenticated public gateway |
| dashboard/index.html, gpu.html | Main/chat and GPU views |
| dashboard/theme.css, theme.js | Theme styles and selection |
| dashboard/telemetry.js | Dials and GPU process panel |
| dashboard/build_theme.py | Embeds shared UI assets |
| dashboard/assets/ | Pipeline illustrations |

Tools: list_runs, run_pipeline, gaussian2d, make_scene, write_fits, stretch_gray,
stretch_div, label_panel, panel, panel_kernel, residual_colorbar, show_row.

Runtime files are under runs/, chat-runs/, tool-artifacts/, hermes-profile/,
and model-state.json. Most are gitignored. Never commit passwords, provider
credentials, or machine-specific configuration. Artifacts do not expire
automatically; manage retained files as needed.

## Scientific scope and limitations

The full experiment generates synthetic FITS images, loads with xDR, aligns
with xRep, matches/subtracts with xPois, fits a dipole with xFit, and saves
figures and measurements. The trial kernel is 1.6 pixels; planted blur is 0.65.

Convergence does not establish scientific adequacy. No variance is supplied:
chi2 is unweighted SSE. Residual fraction is peak absolute fit residual divided
by peak absolute stamp value; multiply by 100 for percent.

The illustration describes a broader architecture including xScan. This demo
does not execute xScan or ingest real survey images. It is not a fully
device-resident implementation: later stages use host-result APIs and xRep
rereads FITS files. Individual helper tools use NumPy/SciPy on CPU.

Each question starts a fresh Hermes turn with recent run metrics, not image
pixels. This is a shared research interface, not isolated multi-user sessions.
Helpers exchange artifact IDs, not arbitrary filesystem paths.

GB10 memory is shared with the CPU. Compute allocations exclude other driver
allocations; system RAM is not GPU-only usage. The 140 W power dial is a display
scale and does not configure a hardware power limit.

Theme attribution/license: dashboard/THEME-NOTICE.md and dashboard/THEME-LICENSE.

## Imported FITS experiments

Run `.venv/bin/python agent_interface/import_observations.py` from the repository
root to import files from `~/Desktop/cuphoton_images` (or `CUPHOTON_IMAGES_DIR`).
Each source is copied unchanged into `runs/observation-<id>/fits/`, with SHA256
verification, plane previews in `figs/`, and provenance in `report.json`.
Imported files appear in the existing Experiment selector and evidence panel.
There is no separate viewer. IMAGE, MASK and VARIANCE replace synthetic stage
labels for these imports. The importer is content-addressed and preserves originals.

These are already-subtracted LSST detector images, not a template/science pair.
Imports do not claim alignment, subtraction, source detection or fitting. Select a
synthetic experiment to enable the notebook pipeline controls. Preview sampling
and contrast are documented in the evidence caption; downloads are full resolution.
Hermes can read import metadata using list_runs; run_pipeline remains synthetic.

Run regression checks with `cd agent_interface && ../.venv/bin/python -m unittest test_observations test_model_control test_imaging_tools -v`.


## Dataset and result storage

Canonical data lives in `/home/nvidia/Desktop/cuPhoton/data/` (ignored by Git):

```text
inputs/observations/<dataset-id>/original.fits
inputs/observations/<dataset-id>/dataset.json
inputs/comparison-pairs/<pair-id>/{science.fits,template.fits,dataset.json}
outputs/analysis/<dataset-id>/<run-id>/
outputs/comparison/<pair-id>/<run-id>/
```

Each result directory contains `previews/` (display PNGs), `products/` (reserved
for derived scientific files), `inputs.json`, `report.json`, and `run.log`.
`fits/` contains links to immutable catalog inputs; `figs` links to `previews`
for compatibility. Existing image filenames and run IDs are preserved. The
legacy `agent_interface/runs/<run-id>` paths are compatibility links.

The Task selector filters the dataset catalog; Dataset / Image pair selects
inputs, and Result run selects a particular execution. `/api/datasets` returns
the catalog and `/api/runs` returns results. Existing `/runs/...` URLs continue
to work through an explicit download allowlist; inputs are not broadly exposed.

Register new observation FITS files and create previews with:

```bash
cd /home/nvidia/Desktop/cuPhoton
.venv/bin/python agent_interface/import_observations.py /absolute/path/to/image.fits
```

This copies the original once, records its original filename and SHA-256,
validates its image planes, and makes the catalog copy read-only. Do not edit
catalog inputs: import a changed file as a new dataset. Reimporting identical
content reuses the dataset and creates a distinct result run. With no filename
arguments, the importer creates new previews for all registered observations.
Do not copy files directly into output directories.

`synthetic-demo-001` is the existing validated synthetic template/science pair.
All six historical comparison runs referenced identical inputs; new runs reuse
that pair. The worker verifies input and notebook hashes, records provenance,
and does not regenerate inputs. Changing the synthetic scene or notebook
requires a separately validated dataset version. Arbitrary real science/template
pairs are not yet supported by this fixed synthetic execution workflow.

Every execution has a unique result directory. Inputs and prior results are never
overwritten. Preview-only imports remain distinct from GPU analysis. The products
folder is currently empty because this workflow saves PNG previews and reports,
not derived scientific FITS arrays. Chat history and standalone tool artifacts
remain in their existing runtime folders. Backups are outside the repository at
`/home/nvidia/.local/state/cuphoton-backups/`.

Storage regression checks:

```bash
cd /home/nvidia/Desktop/cuPhoton/agent_interface
../.venv/bin/python -m unittest test_data_store test_observations test_model_control test_imaging_tools -v
```

### PNG exploratory comparisons

Select **Image Comparison → ComCam PNG pair · 192 → 193 (exploratory)**, then Execute. Sigma defaults to 0 (no extra template blur); its units are downsampled working pixels. The original PNGs remain unchanged in `data/inputs/comparison-pairs/real-demo-001/`. The manifest records SHA256, role assignment (192 template, 193 science), plot crop and mosaic grid.

`png_worker.py` uses CPU NumPy/SciPy, separately from the synthetic cuPhoton GPU notebook. It crops plot borders, downsamples to a maximum side of 1200 pixels, excludes saturated/dark pixels and approximate mosaic seams, aligns star-like features with a global affine transform, and robustly estimates a display brightness gain/offset before subtraction. This is normalized rendered luminance, not flux. Masks are processing exclusions, not detector quality masks; no WCS, variance or significance is recovered from PNG.

Dipole shape fitting is attempted only with at least 20 matched features, median match error below 1.5 working pixels, and overlap correlation at least 0.5. Candidate thresholds are display-contrast heuristics, not signal-to-noise. A successful shape optimizer does not prove motion. Weak global alignment or gain at a fitting bound is prominently warned. Local mosaic distortions are not corrected.

Results: `data/outputs/comparison/real-demo-001/<run-id>/`, with previews, `products/exploration.npz` (reference, aligned_science, difference, valid), registration JSON, report, execution log, input manifest and links under `input-files/`. Invalid pixels in arrays must be excluded using `valid`. Each run preserves input and code hashes.

Validation: `../.venv/bin/python -m unittest test_png_analysis test_data_store test_observations`.

PNG threshold option: `preprocessing.brightness_threshold` in the dataset manifest enables per-image min-max normalization after crop/downsampling, then zeros values <= the threshold before alignment and subtraction. For `real-demo-002` the threshold is 0.5. In this mode the automatic dark/bright-pixel dilation exclusion is bypassed; alpha validity and frame borders remain excluded. Zeroed pixels are retained as background geometry. Reports record normalization bounds and retained fractions; `products/preprocessed.npz` stores both processed inputs. Previous runs are preserved.

### Converted FITS comparison: real-demo-003

Select **real-demo-003 · Rubin FITS · cuPhoton comparison** under Image Comparison. `fits_worker.py` uses the notebook xDataReader, xRep, xPois, xFit operations and exact plotting helpers, with native FITS shape rather than the demo 256×256 shape. Sigma defaults to 1.6; the source data is full-resolution, unthresholded PNG-derived display luminance. Dataset workflow is `fits-exploratory-v1`.

Both FITS images have identical placeholder WCS: xRep reprojection does NOT measure or correct their true alignment. This limitation is shown below every result. Kernel fitting excludes configured date regions, dark gaps, clipped pixels and image edges. The current real-demo-003 pair keeps native 2022×1688 dimensions and zeros only x[1400:1920], y[85:175] to remove the date text; those pixels are excluded. Earlier FITS revisions remain attached to their historical runs. No variance is supplied, so RMS is sqrt(unweighted SSE / fit-pixel count), in display units.

Dipole candidates are selected from nearby opposite-sign residual extrema, not from the notebook's planted star coordinates. xFit runs as an explicitly unvalidated exploratory fit; convergence and peak residual fraction are reported without synthetic truth or center-error metrics. Results include notebook/code/input hashes, backend receipts, previews, working arrays and dipole arrays.


### Dashboard workspaces

Dashboard 3.0 is the default workspace; the Dashboard 2 tab has been removed. The Image Comparison tab uses the Dashboard 3.0 sidebar layout and the real-demo-003 date-removed FITS pair. Generate new comparison records Setup, Load, Align, Subtract, Fit, and Save durations; older reports without stage timing show Not recorded. Dashboard 3.0 is a read-only Rubin DP1 inspector using `data/inputs/imageanalysis/real-demo-ia-001/` and `data/outputs/imageanalysis/real-demo-ia-001/`: overview, synchronized visit/reconstructed-template/difference views, supplied source examples, mask flags and difference variance, twelve xScan stamp triplets, and provenance/downloads. The aligned template is visit minus the existing difference; the original deep coadd is on a separate WCS. Labels are teaching labels, not classifier output. No supplied scripts are executed and no input products are overwritten.

Per-execution tool receipts are embedded beneath the Hermes model selector. Dashboard 3.0 and Image Comparison place Hermes beside the inspection workspace, with four GPU metrics in a vertical column on its right (stacking on smaller screens). Receipts show actual call IDs, bounded arguments/results, status and duration; sensitive structured fields are redacted. The latest twenty executions are restored from `chat-runs/*.job.json` after restart. Historical events without detailed receipts remain labeled accordingly. Memory-controller telemetry has been removed from the embedded panel.

### Hermes comparison-stage tools

`detector`, `alignment`, `subtraction`, and `dipole_fit` use the shared dashboard scheduler and default to `real-demo-003`. Detector runs Setup/Load; Alignment adds Align; Subtraction adds Subtract; Dipole Fit runs the full sequence through Fit/Save. Each new call executes prerequisites from the original registered inputs. They currently support registered `fits-exploratory-v1` pairs, not arbitrary paths or unregistered Rubin source exposures.

Tools return stage status, execution times, preview URLs, applicable metrics, and processing warnings. Supplying `run_id` inspects that run without executing again. A call waits up to twenty seconds for completion; queued/running responses include instructions to poll using the same run ID. Stage-specific runs retain their requested stage in report provenance. A skipped dipole fit is reported as skipped. These capabilities are enabled in both the dashboard Hermes profile and the user's Hermes MCP configuration.

### real-demo-004: Rubin calibrated reconstructed pair

Inputs live in `data/inputs/comparison-pairs/real-demo-004/` beside real-demo-003. `science.fits` is a byte-identical copy of `data/inputs/imageanalysis/real-demo-ia-001/visit.fits` (originally `rubin_DP1/source-fits/visit.fits`). `template.fits` contains float32 visit minus difference with the visit WCS and a conservative mask copied from the difference exposure. It has no fabricated variance plane. `dataset.json` records source hashes, reconstruction, units and mask provenance.

The pair shares the 4072 × 4000 calibrated Rubin grid. Its comparison uses FITS mask flags and finite science variance, keeps valid negative and >1 nJy pixels, and applies no PNG intensity clipping. Fits remain unweighted because reconstructed-template uncertainty is unavailable. This is not independent alignment/subtraction validation. The default kernel sigma is 1.5 pixels, matching the chat-only experiment. Reports use residual_rms_nJy and the UI labels the metric in nJy. real-demo-003 retains its original display-intensity processing and sigma default.

Both pairs are available in Image Comparison and in the four Hermes stage tools. The selected comparison dataset is included in Hermes request context.


### Image Analysis storage: real-demo-ia-001

Canonical inputs are `/home/nvidia/Desktop/cuPhoton/data/inputs/imageanalysis/real-demo-ia-001/`: visit.fits (original filename and contents preserved), template.fits (the original separate-grid coadd), difference.fits, and dataset.json. Outputs are `/home/nvidia/Desktop/cuPhoton/data/outputs/imageanalysis/real-demo-ia-001/`: images/ including FITS cutouts, xcans/ containing NumPy stamps and metadata, and counts.json. The xcans spelling follows the requested folder layout.

The dashboard renderer and asset resolver read these new paths directly. Existing browser URLs under /rubin-assets/images/ continue to work. Legacy /rubin-assets/source-fits/visit.fits and /rubin-assets/xscan/ URLs resolve to the relocated visit.fits and xcans files. The generator script remains in agent_interface/rubin_DP1 and writes to the new output paths. It was not executed during migration. All 23 moved data files were verified against their original SHA-256 checksums. real-demo-004 source provenance paths were updated; its registered input files and saved comparison results were not moved or changed.
