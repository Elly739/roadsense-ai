# RoadSense AI

RoadSense AI is a local prototype for turning prerecorded road video into reviewable traffic measurements. It will add vehicle detection and tracking, calibrated speed estimates, directional counts, and traffic summaries in stages.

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

Open a completed analysis and use **Calibrate average speed** below its video. Draw two lines across the same lane in the order vehicles encounter them, enter the measured road distance between the lines, and calculate. The result is the average speed over that segment for tracked vehicles that cross both gates. For the clearest timing, analyze with `--frame-stride 1`; sparse sampling increases uncertainty. The estimator currently uses original frame indices and reported FPS, so variable-frame-rate footage may have timing error. The dashboard reports speed as an estimate, never as an enforcement measurement. The supplied sample has no measured road distance, so it cannot provide a defensible speed by itself.

## Planned pipeline

See [ROADMAP.md](ROADMAP.md) for architecture decisions, milestones, calibration requirements, and evaluation criteria.
