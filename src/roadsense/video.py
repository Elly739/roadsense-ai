"""Video inspection and reproducible run manifest generation."""

from __future__ import annotations

import hashlib
import json
import math
import uuid
from datetime import datetime, timezone
from pathlib import Path

import cv2

from roadsense import __version__


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def inspect_video(video_path: Path, output_parent: Path) -> Path:
    """Inspect decodable video metadata and save a JSON manifest.

    Only the first frame is decoded here. Avoid scanning an entire video just
    to inspect it; speed calculations must validate per-frame media timestamps
    in the processing pipeline.
    """
    video_path = video_path.expanduser().resolve()
    if not video_path.exists():
        raise FileNotFoundError(f"video does not exist: {video_path}")
    if not video_path.is_file():
        raise ValueError(f"video path is not a file: {video_path}")

    capture = cv2.VideoCapture(str(video_path))
    if not capture.isOpened():
        raise ValueError(f"could not open video (unsupported codec or corrupt file): {video_path}")

    try:
        width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
        fps = float(capture.get(cv2.CAP_PROP_FPS))
        reported_frame_count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
        first_ok, first_frame = capture.read()
        if not first_ok or first_frame is None:
            raise ValueError(f"video opened but no frame could be decoded: {video_path}")
    finally:
        capture.release()

    if width <= 0 or height <= 0:
        raise ValueError(f"video reported invalid dimensions: {width}x{height}")

    reported_duration = (reported_frame_count / fps) if fps > 0 and reported_frame_count > 0 else None
    run_id = uuid.uuid4().hex
    run_dir = output_parent.expanduser().resolve() / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    manifest = {
        "schema_version": 1,
        "analysis_id": run_id,
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "roadsense_version": __version__,
        "status": "video_inspected",
        "input": {
            "filename": video_path.name,
            "path": str(video_path),
            "size_bytes": video_path.stat().st_size,
            "sha256": _sha256(video_path),
        },
        "video": {
            "width_px": width,
            "height_px": height,
            "reported_fps": fps if math.isfinite(fps) and fps > 0 else None,
            "reported_frame_count": reported_frame_count if reported_frame_count > 0 else None,
            "frames_probed": 1,
            "reported_duration_seconds": reported_duration,
            "timestamp_note": "Metadata only; timestamp continuity must be validated before speed analysis.",
        },
        "processing": {"stage": "inspection", "warnings": []},
    }
    manifest_path = run_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return manifest_path
