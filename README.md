# Walkability Analyzer

A comprehensive Python tool for analyzing walking experiments from sensor (IMU + GPS) and video data.

## Features

- **Sensor Data Processing**: Reads and processes accelerometer, gyroscope, and GPS data from CSV files
- **Walking Segmentation**: Automatically detects walking segments using stomp events
- **Gait Analysis**: Computes step detection, cadence, step length, and walking speed
- **Anomaly Detection**: Identifies stops, changes in walking patterns, and unusual segments
- **Video Analysis (SAM2)**: Single-pass SAM2 segmentation yields crowd count, obstacle count, shade fraction, and crosswalk confidence per window — replacing weak classical-CV heuristics
- **OWI Modular Scoring**: Three-module index (MSI motion, EEI environment, PCI physiology) with per-window aggregation and JSON-configurable scoring profiles
- **Polar Heart-Rate Integration**: Aligns Polar CSV exports to sensor timeline; computes HRV-based PCI module
- **Interactive Visualization**: Generates time-series plots and interactive maps with satellite imagery
- **HTML Reports**: Creates comprehensive reports combining all analysis results
- **GUI**: Tkinter interface with preset selector, scoring weights editor, video/SAM2 toggles

## Installation

### Prerequisites

- Python 3.10 or higher
- pip

### Setup

1. Clone or download this repository
2. Create a virtual environment:

```bash
python -m venv venv
```

3. Activate the virtual environment:

**Windows:**
```powershell
.\venv\Scripts\Activate.ps1
```

**Linux/Mac:**
```bash
source venv/bin/activate
```

4. Install dependencies:

```bash
pip install -r requirements.txt
```

5. *(Optional but recommended)* Install SAM2 for accurate video analysis:

```powershell
# CPU-only (laptop)
pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
pip install git+https://github.com/facebookresearch/sam2.git
```

Then download the checkpoint (once):
```
https://dl.fbaipublicfiles.com/segment_anything_2/092824/sam2.1_hiera_tiny.pt
```
Place it at: `walkability_analyzer/video_processing/checkpoints/sam2.1_hiera_tiny.pt`

SAM2 is **auto-detected** at runtime — no flags needed once the checkpoint is present.

## Data Organization

Organize your data in the following structure:

```
data_root/
  Route1/
    sensors_run1.csv
    sensors_run2.csv
    description.txt      # Optional: route description
    video.mp4           # Optional: GoPro recording
  Route2/
    sensors_run1.csv
    description.txt
  ...
```

### Sensor CSV Format

The tool automatically detects column names, but expects:
- Timestamp column (e.g., `timestamp`, `time`)
- Accelerometer: `accel_x`, `accel_y`, `accel_z`
- Gyroscope (optional): `gyro_x`, `gyro_y`, `gyro_z`
- GPS: `latitude`, `longitude` (optional `altitude`)

## Usage

### Basic Usage

Process all routes in a data directory:

```bash
python -m walkability_analyzer --data-root ./test_records/BG_20-10-25 --output-root ./output
```

### Process Specific Route

```bash
python -m walkability_analyzer --data-root ./data --output-root ./output --route Route1
```

### With Video Processing (SAM2 auto-detected)

```bash
python -m walkability_analyzer --data-root ./data --output-root ./output --process-video
```

### Force SAM2 on / off

```bash
# Explicitly enable SAM2
python -m walkability_analyzer --data-root ./data --output-root ./output --process-video --use-sam2

# Force classical CV even if SAM2 is installed
python -m walkability_analyzer --data-root ./data --output-root ./output --process-video --no-video
```

### GUI (recommended for interactive use)

```bash
python run_gui.py
```

### Verbose Output

```bash
python -m walkability_analyzer --data-root ./data --output-root ./output --verbose
```

## Output

The tool generates:

```
output_root/
  Route1/
    <recording>_plot.png            # Time series visualization
    <recording>_map.html            # Interactive map with video annotations
    <recording>_report.html         # Interactive "Walk Replay" report (default) — see below
    <recording>_report_classic.html # Previous static report (also linked from the Summary tab)
    <recording>_video_scores.csv    # Per-window video metrics (when video processed)
    GX01nnnn_proxy.mp4              # Browser-safe H.264 copy of an HEVC GoPro video (when needed)
  Route2/
    ...
  routes_summary.csv               # Summary of all routes (OWI + MSI/EEI/PCI)
```

### Walk Replay report

`<recording>_report.html` is one self-contained file (inline CSS/JS, vendored Leaflet, data embedded as JSON).
Double-click it to open it in Chrome or Edge — no server and no internet needed, except for the map tiles
(Esri street map or satellite imagery; offline, the map falls back to a plain local-plane drawing of the track).
OpenStreetMap and CARTO tile servers are not used because they reject pages opened from disk.

- Replay the walk: the GoPro video, the map marker, the plot cursors and the live gauges all follow one clock
  (sensor time *t*; video time *t_v = t + Δ* from the stomp-clap event, thesis Section 4.2).
- Tabs: Plots, Timeline, Event log, Score, Physiology, Config & data, Summary (printable, A4 via *Export → Print*).
- Keys: `Space` play/pause · `←/→` ±1 s · `Shift+←/→` ±10 s · `[`/`]` previous/next event · `Home`/`End` ·
  `1`–`7` tabs · `T` theme · `F` fullscreen video. Deep links: `report.html#tab=timeline&t=120`.
- **Video location**: the report references the video by a relative path, so keep the folder layout
  (`test_records/...` next to `output/...`) when you move files. HEVC GoPro files are converted once to
  `<name>_proxy.mp4` in the report folder (ffmpeg if installed, otherwise PyAV). LRV files play directly.
  If the video is not found, use **Load video…** in the GoPro panel.
- Generate the previous static report instead with `--report-style classic` (CLI) or *Report: classic* (GUI).

### Pilot series (batch) and synchronization check

```bash
python scripts/run_pilot_batch.py "D:/<series>" --stage all          # sync checks + full pipeline, no SAM2
python scripts/run_pilot_batch.py "D:/<series>" --stage analyze --sam2  # SAM2 video metrics (~30 min / recording)
```

One folder per participant (iPhone CSV + GoPro MP4 + Polar CSV). Output in `output/or_yarden_pilot/`:
per-recording Walk Replay reports and a candidate review sheet (`*_candidate_review.html`), `sync_check/<Pxx>/`
(JSON, figure, clap and stop frame sheets), `series_summary.csv` (one row per recording: data quality, how the
video was aligned, gait, candidate events, heart rate) and `series_candidates.csv` (one row per GNSS candidate,
with an empty `analyst_class` column for the video review).

The video offset Δ is chosen in `sensor_processing/anchors.py`: a visually confirmed clap (the sound must coincide
with the two hands coming together in the video) is matched to an IMU stomp; when both start and end pairs exist,
their intervals must agree (verified alignment); a single pair must agree with the walking-onset estimate; without
any usable stomp the walking onset gives an approximate Δ (about ±1 s), flagged in the report. See the GUI guide.

## Walkability Score (OWI v1 Modular)

The Open Walkability Index (0–100) combines three modules:

| Module | Key | Metrics | Data source |
|---|---|---|---|
| **MSI** | Motion Stability | speed, cadence, regularity, stop ratio, abnormal motion | iPhone IMU + GPS |
| **EEI** | Environmental Exposure | crowd, obstacle load, shade, crosswalk complexity, traffic | GoPro video + SAM2 |
| **PCI** | Physiological Comfort | heart rate elevation, HRV (RMSSD), HR slope | Polar watch CSV |

Modules are optional — missing data is skipped and weights renormalised automatically.  
Six preset scoring profiles are included in `configs/`; custom profiles can be built in the GUI.

Higher scores indicate better walkability.

## Project Structure

```
walkability_analyzer/
  __init__.py
  __main__.py
  cli.py                     # Command-line interface (--process-video, --use-sam2)
  main.py                    # Main analysis pipeline
  config.py                  # Configuration (VideoConfig, SensorConfig, etc.)
  data_structures.py         # Data classes
  io_utils.py                # Data loading utilities
  sensor_processing/
    preprocessing.py         # Data cleaning and feature extraction
    segmentation.py          # Stomp and step detection
    features.py              # Metrics computation
    anomalies.py             # Anomaly detection
  video_processing/
    sync.py                  # Video-sensor synchronization (clap detection)
    analysis.py              # Video content analysis (brightness, crowd, crosswalk)
    detectors.py             # Pluggable per-frame detector callables
    pipeline.py              # Single-pass frame sampling → windowed CSV export
    sam2_detector.py         # SAM2FrameAnalyzer: one SAM2 pass → 5 EEI metrics
    checkpoints/             # SAM2 model checkpoint (sam2.1_hiera_tiny.pt)
  physiology/
    polar_parser.py          # Polar CSV export parsing
    sync.py                  # Polar ↔ sensor timeline alignment
    window_aggregation.py    # Per-window HR / HRV metrics
  scoring/
    walkability.py           # Legacy Cardoso v2 scorer
    owi_modular.py           # OWI v1 Modular (MSI + EEI + PCI)
    score_config.py          # ScoringProfile, ModuleConfig, MetricConfig
  visualization/
    timeseries.py            # Time series plots
    mapping.py               # Interactive maps
    reporting.py             # HTML report generation
cconfigs/                    # Preset scoring profiles (JSON)
run_gui.py                   # Tkinter GUI launcher
run_walkability.py           # CLI wizard launcher
```

## Configuration

Default parameters can be found in `walkability_analyzer/config.py`:

- Stomp detection thresholds
- Step detection parameters
- Stop detection criteria
- Video analysis settings
- Walkability score weights

## Dependencies

| Library | Purpose |
|---|---|
| pandas, numpy, scipy | Data manipulation and signal processing |
| matplotlib | Time series plots |
| folium | Interactive route maps |
| opencv-python | Frame sampling, classical CV detectors |
| librosa, soundfile | Audio clap detection for video sync |
| torch, torchvision | SAM2 backbone (optional, CPU or CUDA) |
| sam2 | SAM2 segmentation model (optional) |
| scikit-learn | Anomaly detection utilities |

## Troubleshooting

### No GPS data
The tool still processes IMU data and generates limited metrics.

### Video processing fails
Ensure `opencv-python` and `librosa` are installed. If clap sync fails, the video step is skipped gracefully.

### SAM2 not loading
Check that the checkpoint exists at `walkability_analyzer/video_processing/checkpoints/sam2.1_hiera_tiny.pt` and that `torch` + `sam2` are installed in the active venv.

### Import errors
```bash
pip install -r requirements.txt
```

## Future Enhancements

- Custom configuration files (YAML/JSON)
- Advanced video analysis (object detection, crosswalk recognition)
- Real-time analysis mode
- Export to additional formats (JSON, Excel)
- Web-based dashboard

## License

This project is provided as-is for research and educational purposes.

## Authors

Walkability Research Team

## Citation

If you use this tool in your research, please cite appropriately.
