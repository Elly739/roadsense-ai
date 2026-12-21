# RoadSense AI

RoadSense AI is a local prototype for turning prerecorded road video into reviewable traffic measurements, including vehicle detection and tracking, directional counts, and calibrated average speed estimates.

Speed values are estimates for research and planning. They are not certified measurements or suitable for enforcement.

## Current status

The prototype can inspect a video, detect and track vehicles, count track IDs crossing a configurable virtual line, review results in a local dashboard, and estimate average speeds between two measured gates.

## Requirements

- Python 3.11 or newer
- PowerShell on Windows, or a shell with equivalent virtual environment commands

## Setup (Windows PowerShell)

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e .
```

Install detection dependencies with `python -m pip install -e ".[vision]"`. This installs Ultralytics, its PyTorch dependencies, and the FFmpeg encoder used to create browser-playable H.264 video; the first analysis also downloads model weights. The project environment is isolated in `.venv`; do not use bare `pip` outside an activated environment.

When updating dependencies on Windows, stop the running dashboard with `Ctrl+C` first so the `roadsense.exe` launcher is not locked during installation.

If the Python launcher does not find 3.14, run `py --list` and use an installed version that is 3.11 or newer, for example `py -3.13 -m venv .venv`.

## Inspect a video

```powershell
roadsense inspect "C:\path\to\road-video.mp4"
```

The command creates a unique folder under `outputs/` containing `manifest.json`. Use `--output-dir` to choose a different location. It does not upload or modify the input video.

### Download a sample clip

If you do not have road footage yet, download the sample described in [data/SAMPLES.md](data/SAMPLES.md):

```powershell
New-Item -ItemType Directory -Force data\samples | Out-Null
curl.exe -fL --retry 3 -o data\samples\traffic_flow.mp4 "https://videos.pexels.com/video-files/2103099/2103099-hd_1920_1080_30fps.mp4"
roadsense inspect "$PWD\data\samples\traffic_flow.mp4"
```

The downloaded video is ignored by Git so the footage is not committed to the project repository.

## Detect and track vehicles

After installing the `vision` extra, run:

```powershell
roadsense analyze "$PWD\data\samples\traffic_flow.mp4"
```

This uses the small `yolo11n.pt` model and ByteTrack by default. Each run writes an H.264 MP4 for browser playback, per-frame `tracks.jsonl`, `crossings.json`, and an updated manifest under `outputs/<analysis-id>/`. It counts each tracked ID at most once when it crosses the configured image-plane line. This is a prototype count: missed detections and ID switches can affect accuracy.

The default line is `0.05,0.65,0.95,0.65` (normalized `x1,y1,x2,y2`). Adjust it for the camera view with `--count-line`, for example `--count-line 0.1,0.7,0.9,0.7`. Directions are relative to the line orientation in the image, not compass directions. Place the line where vehicles are visible and separated.

For a quicker CPU preview, process every tenth frame and stop after 60 processed frames:

```powershell
roadsense analyze "$PWD\data\samples\traffic_flow.mp4" --frame-stride 10 --max-frames 60
```

Frame skipping is for quick previews. Use `--frame-stride 1` when reviewing tracking and line-count quality.

## Open the dashboard

Install the local API dependencies and start the app:

```powershell
python -m pip install -e ".[vision,api]"
roadsense serve
```

Open http://127.0.0.1:8000. The dashboard lists analyses in `outputs/`, plays annotated video, shows track and line-crossing summaries, and lets you upload a clip for a new analysis. Processing stays on this computer. The first dashboard version is served directly by FastAPI and does not need Node.js.

### Calibrate average segment speed

The two gates are virtual tripwires. RoadSense records the crossing time for each tracked vehicle at gate A and gate B. A vehicle contributes a speed only when the **same tracking ID** crosses both gates. The elapsed time and measured road distance give average segment speed:

```text
speed (km/h) = measured distance (m) / elapsed time (s) × 3.6
```

In the dashboard, select an analysis and follow these steps:

1. Choose **Place gate A** and drag a line across the full width of one lane, like a finish line.
2. Draw gate B across that same lane farther along the vehicles’ direction of travel. The lines must intersect the same vehicle path; drawing each line across a different lane cannot produce a matched speed.
3. Enter the actual road distance between the lines. Measure along the road; do not estimate it from pixels or the displayed image.
4. Choose **Calculate speeds**. The results show how many tracks crossed A, B, and both, followed by per-vehicle estimates and aggregate values.

Example: a vehicle takes 12.27 seconds to travel a measured 10 metres. Its estimated average speed is `10 / 12.27 × 3.6 = 2.93 km/h`. If the entered distance is only 0.1 metres, the same crossing time gives `0.03 km/h`. The input must reflect the real separation between gates.

Seeing many vehicles touch a line in the video does not mean all have a speed estimate. Some may cross only one gate, and tracking IDs can change after occlusion. The supplied sample run processes only a limited number of frames by default, which can miss later crossings. For higher continuity, use `--frame-stride 1`; use `--max-frames 0` to process the whole clip, which takes longer on CPU. A sample clip without measured road distance cannot provide a defensible speed by itself.

The estimator uses original frame indices and the video's reported FPS, so variable-frame-rate footage may have timing error. These speeds are estimates for research and planning, never enforcement measurements.

### Compare estimates with independent measurements

Speed accuracy needs independent reference measurements for the same vehicles and road segment. Create a CSV that maps each dashboard track ID to a separately measured speed:

```csv
track_id,reference_speed_kmh
10,18.4
24,21.0
```

Then compare only matching IDs:

```powershell
$analysisId = "replace-with-analysis-id"
roadsense evaluate-speed "outputs\$analysisId\manifest.json" "data\speed-references.csv" --output "outputs\speed-evaluation.json"
```

The report includes matched-vehicle count, mean absolute error, signed bias, and IDs that had no match. Do not evaluate against values derived from RoadSense itself. There is no reference speed data for the bundled sample, so no accuracy claim is available yet.

## Planned pipeline

See [ROADMAP.md](ROADMAP.md) for architecture decisions, milestones, calibration requirements, and evaluation criteria.
