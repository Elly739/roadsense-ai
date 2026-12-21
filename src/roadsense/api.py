"""Local API and dashboard for reviewing RoadSense analyses."""

from __future__ import annotations

import json
import re
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from roadsense.speed import estimate_segment_speeds
from roadsense.tracking import analyze_video


PROJECT_ROOT = Path(__file__).resolve().parents[2]
OUTPUT_DIR = PROJECT_ROOT / "outputs"
UPLOAD_DIR = PROJECT_ROOT / "data" / "uploads"
STATIC_DIR = Path(__file__).resolve().parent / "static"
MAX_UPLOAD_BYTES = 512 * 1024 * 1024
ALLOWED_SUFFIXES = {".mp4", ".avi", ".mov", ".mkv", ".webm"}
ALLOWED_ARTIFACTS = {"annotated.mp4", "tracks.jsonl", "crossings.json", "speeds.json"}

app = FastAPI(title="RoadSense AI", version="0.1.0")
_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="roadsense-analysis")
_jobs: dict[str, dict[str, Any]] = {}
_jobs_lock = threading.Lock()


class SpeedCalibrationRequest(BaseModel):
    distance_m: float = Field(gt=0, le=10000)
    gate_a: tuple[float, float, float, float]
    gate_b: tuple[float, float, float, float]


def _safe_analysis_dir(analysis_id: str) -> Path:
    if not re.fullmatch(r"[a-f0-9]{32}", analysis_id):
        raise HTTPException(status_code=404, detail="Analysis not found")
    directory = (OUTPUT_DIR / analysis_id).resolve()
    if directory.parent != OUTPUT_DIR.resolve() or not directory.is_dir():
        raise HTTPException(status_code=404, detail="Analysis not found")
    return directory


def _public_manifest(path: Path) -> dict[str, Any]:
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        raise HTTPException(status_code=500, detail="Analysis manifest could not be read")
    manifest.get("input", {}).pop("path", None)
    return manifest


def _run_job(job_id: str, video_path: Path, options: dict[str, Any]) -> None:
    with _jobs_lock:
        _jobs[job_id]["status"] = "running"

    def update_progress(progress: float, stage: str, message: str) -> None:
        with _jobs_lock:
            job = _jobs.get(job_id)
            if job is not None:
                job.update(progress=round(progress, 3), stage=stage, message=message)

    try:
        manifest_path = analyze_video(
            video_path,
            OUTPUT_DIR,
            model_name=options["model_name"],
            confidence=options["confidence"],
            frame_stride=options["frame_stride"],
            max_frames=options["max_frames"],
            count_line=options["count_line"],
            on_progress=update_progress,
        )
        with _jobs_lock:
            _jobs[job_id].update(
                status="complete",
                progress=1.0,
                stage="complete",
                message="Analysis complete",
                analysis_id=manifest_path.parent.name,
            )
    except Exception as exc:  # surfaced to the local dashboard as a job error
        with _jobs_lock:
            _jobs[job_id].update(status="error", error=f"{type(exc).__name__}: {exc}", message="Analysis failed")


@app.get("/api/v1/analyses")
def list_analyses() -> dict[str, list[dict[str, Any]]]:
    items: list[dict[str, Any]] = []
    if OUTPUT_DIR.exists():
        for manifest_path in OUTPUT_DIR.glob("*/manifest.json"):
            try:
                manifest = _public_manifest(manifest_path)
            except HTTPException:
                continue
            items.append(manifest)
    items.sort(key=lambda item: item.get("created_at_utc", ""), reverse=True)
    return {"analyses": items}


@app.get("/api/v1/analyses/{analysis_id}")
def get_analysis(analysis_id: str) -> dict[str, Any]:
    directory = _safe_analysis_dir(analysis_id)
    manifest_path = directory / "manifest.json"
    if not manifest_path.is_file():
        raise HTTPException(status_code=404, detail="Analysis not found")
    return _public_manifest(manifest_path)


@app.get("/api/v1/analyses/{analysis_id}/artifacts/{filename}")
def get_artifact(analysis_id: str, filename: str) -> FileResponse:
    if filename not in ALLOWED_ARTIFACTS:
        raise HTTPException(status_code=404, detail="Artifact not found")
    directory = _safe_analysis_dir(analysis_id)
    artifact = directory / filename
    if not artifact.is_file():
        raise HTTPException(status_code=404, detail="Artifact not found")
    media_type = "video/mp4" if filename.endswith(".mp4") else "application/jsonl" if filename.endswith(".jsonl") else "application/json"
    # Keep video inline so the browser video element can stream it; other
    # artifacts download with a useful filename.
    return FileResponse(
        artifact,
        media_type=media_type,
        filename=None if filename.endswith(".mp4") else filename,
    )


@app.post("/api/v1/analyses/{analysis_id}/speed-calibration")
def calibrate_analysis_speed(analysis_id: str, calibration: SpeedCalibrationRequest) -> dict[str, Any]:
    directory = _safe_analysis_dir(analysis_id)
    manifest_path = directory / "manifest.json"
    tracks_path = directory / "tracks.jsonl"
    if not manifest_path.is_file() or not tracks_path.is_file():
        raise HTTPException(status_code=409, detail="Run vehicle analysis before calibrating speed")

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=500, detail="Analysis manifest could not be read") from exc
    video = manifest.get("video", {})
    processing = manifest.get("processing", {})
    try:
        summary = estimate_segment_speeds(
            tracks_path,
            width=int(video["width_px"]),
            height=int(video["height_px"]),
            fps=float(video["reported_fps"]),
            distance_m=calibration.distance_m,
            gate_a=calibration.gate_a,
            gate_b=calibration.gate_b,
            frame_stride=int(processing.get("frame_stride", 1)),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    config = {
        "method": "two_gate_average_segment_speed",
        "distance_m": calibration.distance_m,
        "gate_a": list(calibration.gate_a),
        "gate_b": list(calibration.gate_b),
        "timestamp_basis": summary["timestamp_basis"],
    }
    (directory / "speeds.json").write_text(
        json.dumps({"calibration": config, "summary": summary}, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    manifest["processing"]["speed_calibration"] = config
    manifest["processing"]["speed_summary"] = summary
    manifest["processing"].setdefault("outputs", {})["speeds"] = "speeds.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return {"calibration": config, "summary": summary}


@app.post("/api/v1/jobs", status_code=202)
async def create_job(
    file: UploadFile = File(...),
    model_name: str = Form("yolo11n.pt"),
    confidence: float = Form(0.25),
    frame_stride: int = Form(2),
    max_frames: int = Form(300),
    count_line: str = Form("0.05,0.65,0.95,0.65"),
) -> dict[str, str]:
    uploaded_name = Path(file.filename or "video.mp4")
    suffix = uploaded_name.suffix.lower()
    if not suffix:
        # pathlib treats a dot-prefixed basename such as ".mp4" as having no
        # suffix. Support that name directly, then fall back to browser MIME.
        suffix = {
            ".mp4": ".mp4",
            ".mov": ".mov",
            ".avi": ".avi",
            ".webm": ".webm",
            ".mkv": ".mkv",
        }.get(uploaded_name.name.lower(), "") or {
            "video/mp4": ".mp4",
            "video/quicktime": ".mov",
            "video/x-msvideo": ".avi",
            "video/webm": ".webm",
            "video/x-matroska": ".mkv",
        }.get(file.content_type or "", "")
    if suffix not in ALLOWED_SUFFIXES:
        raise HTTPException(status_code=415, detail="Upload an MP4, AVI, MOV, MKV, or WebM video")
    if not 0 <= confidence <= 1:
        raise HTTPException(status_code=422, detail="confidence must be between 0 and 1")
    if frame_stride < 1 or max_frames < 0:
        raise HTTPException(status_code=422, detail="frame_stride must be positive and max_frames cannot be negative")
    try:
        coords = [float(value.strip()) for value in count_line.split(",")]
    except ValueError:
        raise HTTPException(status_code=422, detail="count_line must contain four comma-separated normalized numbers")
    if len(coords) != 4 or any(value < 0 or value > 1 for value in coords):
        raise HTTPException(status_code=422, detail="count_line must contain four numbers between 0 and 1")

    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    job_id = uuid.uuid4().hex
    video_path = UPLOAD_DIR / f"{job_id}{suffix}"
    total_bytes = 0
    try:
        with video_path.open("wb") as destination:
            while chunk := await file.read(1024 * 1024):
                total_bytes += len(chunk)
                if total_bytes > MAX_UPLOAD_BYTES:
                    raise HTTPException(status_code=413, detail="Maximum upload size is 512 MB")
                destination.write(chunk)
    except Exception:
        video_path.unlink(missing_ok=True)
        raise
    finally:
        await file.close()
    if total_bytes == 0:
        video_path.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="Uploaded video is empty")

    options = {
        "model_name": model_name,
        "confidence": confidence,
        "frame_stride": frame_stride,
        "max_frames": max_frames,
        "count_line": count_line,
    }
    with _jobs_lock:
        _jobs[job_id] = {
            "job_id": job_id,
            "status": "queued",
            "progress": 0.0,
            "stage": "queued",
            "message": "Waiting for the local analysis worker",
            "analysis_id": None,
            "error": None,
        }
    _pool.submit(_run_job, job_id, video_path, options)
    return {"job_id": job_id, "status": "queued"}


@app.get("/api/v1/jobs/{job_id}")
def get_job(job_id: str) -> dict[str, Any]:
    with _jobs_lock:
        job = _jobs.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Job not found")
        return dict(job)


app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="dashboard")
