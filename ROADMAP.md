# RoadSense AI — Prototype Plan

## Product goal

RoadSense AI turns prerecorded road video into reviewable traffic measurements: detected and tracked vehicles, estimated speeds when calibration supports them, directional counts, and a concise traffic summary. It is a research and planning prototype. Speeds are estimates, not enforcement measurements.

## Decisions for v1

- **Input:** local prerecorded MP4 first; accept other formats only when OpenCV/FFmpeg can decode them. No live camera integration in v1.
- **First deliverable:** a reproducible Python command-line pipeline that reads a video and produces an annotated video plus machine-readable results. Add the web interface after that pipeline works end to end.
- **Detection and tracking:** use a replaceable detector interface and a pretrained vehicle detector; start with Ultralytics YOLO and ByteTrack. Confirm model and package licensing before distributing the application or weights. Keep supported classes explicit (car, motorcycle, bus, truck); treat other road users as future scope unless the selected model supports them reliably.
- **Speed:** provide two modes: calibrated road-plane homography as the main method, and two known-distance virtual lines as a simpler validation/fallback mode. Never infer metres from pixels without a documented scale/calibration.
- **Persistence:** local files plus SQLite for analysis metadata and summaries. Save frame-level observations as versioned JSONL or CSV rather than one database row per frame.
- **Interface:** FastAPI serves a local dashboard and API from one process, with no separate Node build step in the prototype. Keep processing independent so CLI and dashboard share the same implementation.
- **Deployment:** local development on a laptop; Docker is optional once the local pipeline is stable. No cloud, Redis, distributed workers, or edge hardware in v1.

## Processing flow

1. Validate the input path, codec, dimensions, frame rate, duration, and timestamps; record the source file hash and processing configuration.
2. Decode frames and preserve presentation timestamps where available. Use elapsed media time for speed calculations rather than assuming every file has a perfectly constant frame rate.
3. Detect vehicle classes and track detections across frames, recording track IDs, confidence, bounding boxes, and frame/time.
4. Use the bottom-centre of each box as the approximate road contact point. Apply a user-provided image-to-road-plane mapping when calibrated; otherwise mark speed unavailable.
5. Estimate speed over a configurable time window, smooth only valid observations, and reject short, interrupted, implausible, or out-of-calibration tracks. Store quality/status alongside each estimate.
6. Count each track once when it crosses a configured directed line. Derive density and congestion from a defined road region, time window, and documented thresholds; label these as prototype heuristics.
7. Write an annotated video, per-track metrics, time-bucketed traffic summaries, calibration/configuration, and a run report including warnings and processing performance.

## Calibration and measurement rules

The homography requires four or more well-spread image points on the same approximately flat road plane, paired with their measured coordinates in metres. A single scale factor is only valid in a limited region with suitable geometry. Calibration must be saved with the video dimensions and reviewed visually; changing resolution or camera framing invalidates it. This method estimates motion on the road plane and is less reliable for occluded vehicles, ramps, large bounding-box errors, and non-planar roads.

For line timing, measure the physical distance between two lines along the vehicle travel direction. Estimate speed from elapsed time between crossings, and require the same tracked vehicle to cross both lines in order. This mode is easier to validate but reports speed over that segment, not instantaneous speed.

Both modes must expose an estimate-quality flag and the basis used. Do not show a numeric speed when calibration is missing or the track lacks adequate observations. Any displayed aggregate must state how many vehicles contributed.

## Repository layout

```text
roadsense-ai/
  ROADMAP.md
  README.md
  pyproject.toml
  .gitignore
  configs/
    example-analysis.yaml
  data/                    # documented external samples; video files are ignored by git
  src/roadsense/
    cli.py
    video.py
    manifest.py
    detection/
      base.py
      yolo.py
    tracking.py
    calibration.py
    speed.py
    counting.py
    traffic.py
    annotation.py
    pipeline.py
    schemas.py
    storage.py
  outputs/                 # generated artifacts; ignored by git
  tests/
    fixtures/
    test_calibration.py
    test_speed.py
    test_counting.py
    test_video_timestamps.py
  api/                      # add after the CLI pipeline is stable
  web/                      # add after the API contract is stable
```

Keep interfaces and data contracts stable: one analysis config, one versioned observation schema, and one summary schema. Each run should have a unique ID and its own output directory.

## Milestones and exit criteria

### 0. Define a measurable pilot

Choose one fixed-camera clip with permission to use it, a mostly planar road area, adequate resolution, and visible vehicles. Record the intended direction(s), usable region, and a small manually reviewed ground-truth set: vehicle crossings and, if possible, speed references. Document clip provenance and privacy constraints.

**Exit:** sample clip, calibration measurements, and a written evaluation protocol are available. Without speed ground truth, evaluate detection/tracking/counting only and do not claim speed accuracy.

### 1. Video ingestion and reproducibility

Create the Python package, environment/dependency lock, CLI, input validation, timestamp-aware frame reader, run configuration, and output folder convention.

**Exit:** one command inspects a clip and emits a run manifest with dimensions, duration, timing, and any decoding warnings.

### 2. Detection and tracking

Add the detector adapter, vehicle class mapping, ByteTrack integration, annotations, and track observation output. Capture model name/version, weights identity, thresholds, and runtime device in the manifest.

**Exit:** a sample clip produces playable annotated output and stable, inspectable track records; known model limitations are documented.

### 3. Calibrated speed and counting

Add calibration authoring/validation, homography conversion, line-to-line speed mode, track quality rules, smoothing, and directed virtual-line counting. **Current implementation:** the dashboard supports two image-plane gates and a measured distance, computes and saves per-track and aggregate segment speeds, and reports gate A, gate B, and matched tracking-ID counts. The `evaluate-speed` CLI compares estimates with independent per-track reference measurements and reports MAE and signed bias.

**Exit:** synthetic/unit cases validate geometry and timing; on a manually measured clip, report speed MAE and bias only for eligible vehicles, plus sample count and exclusions. Set an initial target after the baseline is measured; 5 km/h MAE is a stretch target for suitable, well-calibrated footage, not a promise.

### 4. Traffic summaries

Produce per-class counts, directional flow by time bucket, speed distributions, and transparent density/congestion heuristics based on a configured region and interval. Keep thresholds in configuration.

**Exit:** summary values can be traced to underlying tracks and configuration, and a human can reproduce the counts on the pilot clip.

### 5. Local API and dashboard

Add FastAPI endpoints for upload, analysis status/results, and artifact access. Run processing as a single bounded local background task. Serve a responsive dashboard for video review, calibration, and results.

**Exit:** user can submit a clip, configure calibration, follow a run, review annotated video and metrics, and export results. Restrict upload size/type, generate safe filenames, and avoid serving arbitrary filesystem paths.

### 6. Evaluation and prototype release

Evaluate on more than one clip/camera where available. Report detection quality on a labeled subset, ID switches or a suitable tracking measure, count precision/recall, speed MAE/bias and eligible sample size, and processing FPS/hardware. Document failure cases and calibration procedure.

**Exit:** reproducible setup instructions, sample configuration, evaluation report, limitations, and a tagged prototype release.

## Evaluation protocol

- **Detection:** label a representative frame subset and calculate precision/recall by class at a stated IoU threshold.
- **Tracking:** review identity continuity and report a defined metric (for example IDF1) if adequate ground truth exists.
- **Counting:** manually count line crossings by direction and compare absolute and percentage error.
- **Speed:** use independent reference speeds with a stated measurement method; report MAE, bias, number of eligible vehicles, and exclusions by calibration mode.
- **Performance:** report processing FPS, input FPS, resolution, model, device, and whether output encoding is included.
- Avoid a single headline accuracy number across clips with different cameras, geometry, and traffic conditions.

## Prototype risks and mitigations

| Risk | Plan |
|---|---|
| Perspective or poor calibration distorts speed | Save calibration per camera/video setup, validate road-plane points, provide line timing, and suppress invalid estimates. |
| Occlusion and ID switches corrupt measurements | Require track continuity and minimum observation/crossing conditions; retain quality flags. |
| Variable frame rate or dropped frames distort timing | Use media timestamps where possible; detect and report timing gaps. |
| Congestion labels lack a universal definition | Make thresholds and region explicit; present as configurable heuristics. |
| Model license or weight availability changes distribution rights | Verify licenses and terms before packaging or publishing model weights. |
| Video privacy and storage | Use consented/public footage, local-by-default processing, retention controls, and no plate recognition. |
| Scope expands before the estimator is validated | Gate dashboard/API work on a working CLI and measured pipeline results. |

## Explicitly out of scope for v1

Live CCTV/IP camera ingestion, license plate recognition, automated enforcement, traffic signal control, multi-camera re-identification, cloud-scale processing, and edge-device optimization.

## Current status and next task

The local prototype now supports video inspection, YOLO vehicle detection, ByteTrack IDs, annotated playback, line counts, dashboard uploads, two-gate average speed estimates, and speed-result review in the dashboard and manifests. The next task is to collect independent speed references for several vehicles on a clip with a physically measured gate distance, run `roadsense evaluate-speed`, and record matched sample count, MAE, bias, and tracking exclusions. The bundled sample has no measured speed ground truth, so it cannot validate accuracy.
