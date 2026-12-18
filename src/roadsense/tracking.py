"""Vehicle detection and persistent tracking using Ultralytics ByteTrack."""

from __future__ import annotations

import json
import math
import colorsys
import subprocess
from collections import Counter
from pathlib import Path
from time import perf_counter
from typing import Any, Callable

import cv2
import numpy as np

from roadsense.video import inspect_video
from roadsense.counting import VirtualLine, VirtualLineCounter


# COCO class IDs supported by the initial prototype.
VEHICLE_CLASSES = {2: "car", 3: "motorcycle", 5: "bus", 7: "truck"}


def _track_color(track_id: int | None, class_id: int) -> tuple[int, int, int]:
    """Return a bright, repeatable BGR color for an ID or class."""
    seed = track_id if track_id is not None else class_id * 17
    hue = ((seed * 0.61803398875) % 1.0)
    red, green, blue = colorsys.hsv_to_rgb(hue, 0.78, 0.96)
    return int(blue * 255), int(green * 255), int(red * 255)


def _draw_detections(
    frame: np.ndarray,
    detections: list[dict[str, Any]],
    *,
    line: VirtualLine,
    crossing_count: int,
) -> np.ndarray:
    """Draw compact boxes and labels without Ultralytics' oversized defaults."""
    height, width = frame.shape[:2]
    p1, p2 = line.pixels(width, height)
    cv2.line(frame, p1, p2, (0, 220, 255), max(2, round(width / 900)), cv2.LINE_AA)
    hud = f"Line crossings: {crossing_count}"
    cv2.putText(
        frame,
        hud,
        (max(12, round(width * 0.02)), max(28, round(height * 0.06))),
        cv2.FONT_HERSHEY_SIMPLEX,
        max(0.55, min(0.85, width / 1920 * 0.8)),
        (255, 255, 255),
        max(2, round(width / 1000)),
        cv2.LINE_AA,
    )
    font_scale = max(0.42, min(0.62, width / 1920 * 0.62))
    box_thickness = max(2, round(width / 1000))
    text_thickness = max(1, round(width / 1400))
    for item in detections:
        x1, y1, x2, y2 = (int(round(value)) for value in item["bbox_xyxy_px"])
        x1, x2 = max(0, min(width - 1, x1)), max(0, min(width - 1, x2))
        y1, y2 = max(0, min(height - 1, y1)), max(0, min(height - 1, y2))
        color = _track_color(item["track_id"], item["class_id"])
        cv2.rectangle(frame, (x1, y1), (x2, y2), color, box_thickness)

        track_label = f"ID {item['track_id']} " if item["track_id"] is not None else ""
        label = f"{track_label}{item['class_name']} {item['confidence']:.2f}"
        (text_width, text_height), baseline = cv2.getTextSize(
            label, cv2.FONT_HERSHEY_SIMPLEX, font_scale, text_thickness
        )
        label_x = max(0, min(x1, width - text_width - 6))
        label_y = y1 - text_height - baseline - 6
        if label_y < 0:
            label_y = min(height - text_height - baseline - 4, y2 + 4)
        cv2.rectangle(
            frame,
            (label_x, label_y),
            (min(width - 1, label_x + text_width + 6), min(height - 1, label_y + text_height + baseline + 4)),
            color,
            thickness=-1,
        )
        cv2.putText(
            frame,
            label,
            (label_x + 3, label_y + text_height + 1),
            cv2.FONT_HERSHEY_SIMPLEX,
            font_scale,
            (255, 255, 255),
            text_thickness,
            cv2.LINE_AA,
        )
    return frame


def _transcode_browser_video(source: Path, destination: Path) -> None:
    """Encode an H.264 MP4 that current browsers can play inline."""
    try:
        import imageio_ffmpeg
    except ImportError as exc:
        raise ImportError('browser-playable video output requires imageio-ffmpeg; install it with: python -m pip install -e ".[vision]"') from exc

    result = subprocess.run(
        [
            imageio_ffmpeg.get_ffmpeg_exe(),
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(source),
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-crf",
            "24",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(destination),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0 or not destination.is_file() or destination.stat().st_size == 0:
        destination.unlink(missing_ok=True)
        details = (result.stderr or "ffmpeg failed without details").strip()[-1200:]
        raise RuntimeError(f"could not create browser-playable H.264 video: {details}")
    source.unlink(missing_ok=True)


def analyze_video(
    video_path: Path,
    output_parent: Path,
    *,
    model_name: str = "yolo11n.pt",
    confidence: float = 0.25,
    device: str | None = None,
    frame_stride: int = 1,
    max_frames: int = 0,
    count_line: str = "0.05,0.65,0.95,0.65",
    on_progress: Callable[[float, str, str], None] | None = None,
) -> Path:
    """Detect/track supported vehicle classes and save an annotated MP4 + JSONL.

    Returns the path to the updated analysis manifest. This stage does not
    calculate speed; frame index and detector/tracker observations are retained
    for later measurement stages.
    """
    if not 0.0 <= confidence <= 1.0:
        raise ValueError("confidence must be between 0 and 1")
    if frame_stride < 1:
        raise ValueError("frame_stride must be at least 1")
    if max_frames < 0:
        raise ValueError("max_frames cannot be negative")
    try:
        line_values = tuple(float(value.strip()) for value in count_line.split(","))
    except ValueError as exc:
        raise ValueError("count_line must be four comma-separated numbers between 0 and 1") from exc
    if len(line_values) != 4:
        raise ValueError("count_line must be four comma-separated numbers between 0 and 1")
    line = VirtualLine.from_normalized(line_values)  # type: ignore[arg-type]

    try:
        from ultralytics import YOLO
    except ImportError as exc:
        raise ImportError('vehicle tracking requires the optional dependencies; install them with: python -m pip install -e ".[vision]"') from exc

    if on_progress:
        on_progress(0.02, "inspecting", "Checking the video and preparing the analysis")
    manifest_path = inspect_video(video_path, output_parent)
    run_dir = manifest_path.parent
    manifest: dict[str, Any] = json.loads(manifest_path.read_text(encoding="utf-8"))
    source = Path(manifest["input"]["path"])

    started = perf_counter()
    if on_progress:
        on_progress(0.1, "loading_model", "Loading the detector; the first run may download model weights")
    model = YOLO(model_name)
    if on_progress:
        on_progress(0.18, "processing", "Detecting and tracking vehicles")
    counts: Counter[str] = Counter()
    unique_tracks: set[int] = set()
    line_counter = VirtualLineCounter(line)
    observation_count = 0
    frame_count = 0

    capture = cv2.VideoCapture(str(source))
    if not capture.isOpened():
        raise ValueError(f"could not reopen video for tracking: {source}")
    fps = float(capture.get(cv2.CAP_PROP_FPS))
    width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
    if not math.isfinite(fps) or fps <= 0:
        capture.release()
        raise ValueError("video has no usable frame rate; cannot write annotated output")

    intermediate_video = run_dir / "annotated_source.mp4"
    output_video = run_dir / "annotated.mp4"
    track_file = run_dir / "tracks.jsonl"
    output_fps = fps / frame_stride
    writer = cv2.VideoWriter(
        str(intermediate_video), cv2.VideoWriter_fourcc(*"mp4v"), output_fps, (width, height)
    )
    if not writer.isOpened():
        capture.release()
        raise OSError(f"could not create annotated video: {output_video}")

    reported_frames = manifest.get("video", {}).get("reported_frame_count") or 0
    estimated_processed_frames = math.ceil(reported_frames / frame_stride) if reported_frames else 0
    if max_frames:
        estimated_processed_frames = min(estimated_processed_frames, max_frames) if estimated_processed_frames else max_frames

    try:
        with track_file.open("w", encoding="utf-8", newline="\n") as records:
            results = model.track(
                source=str(source),
                stream=True,
                persist=True,
                tracker="bytetrack.yaml",
                classes=list(VEHICLE_CLASSES),
                conf=confidence,
                device=device,
                vid_stride=frame_stride,
                verbose=False,
            )
            try:
                for processed_index, result in enumerate(results):
                    if max_frames and processed_index >= max_frames:
                        break
                    frame_index = processed_index * frame_stride
                    boxes = result.boxes
                    frame_detections: list[dict[str, Any]] = []
                    if boxes is not None and len(boxes) > 0:
                        coords = boxes.xyxy.cpu().tolist()
                        class_ids = boxes.cls.int().cpu().tolist()
                        confidences = boxes.conf.cpu().tolist()
                        ids = boxes.id.int().cpu().tolist() if boxes.id is not None else [None] * len(coords)
                        for bbox, class_id, score, track_id in zip(coords, class_ids, confidences, ids):
                            label = VEHICLE_CLASSES.get(int(class_id))
                            if label is None:
                                continue
                            observation = {
                                "frame_index": frame_index,
                                "track_id": int(track_id) if track_id is not None else None,
                                "class_id": int(class_id),
                                "class_name": label,
                                "confidence": float(score),
                                "bbox_xyxy_px": [float(value) for value in bbox],
                            }
                            frame_detections.append(observation)
                            records.write(json.dumps(observation, separators=(",", ":")) + "\n")
                            observation_count += 1
                            counts[label] += 1
                            if track_id is not None:
                                unique_tracks.add(int(track_id))
                            x1, _, x2, y2 = observation["bbox_xyxy_px"]
                            line_counter.update(
                                track_id=observation["track_id"],
                                point_px=((x1 + x2) / 2.0, y2),
                                class_name=label,
                                frame_index=frame_index,
                                width=width,
                                height=height,
                            )

                    annotated = _draw_detections(
                        result.orig_img.copy(),
                        frame_detections,
                        line=line,
                        crossing_count=len(line_counter.events),
                    )
                    if annotated.shape[1] != width or annotated.shape[0] != height:
                        annotated = cv2.resize(annotated, (width, height))
                    writer.write(annotated)
                    frame_count += 1
                    if on_progress and (frame_count == 1 or frame_count % 5 == 0):
                        fraction = (
                            min(1.0, frame_count / estimated_processed_frames)
                            if estimated_processed_frames
                            else 0.0
                        )
                        on_progress(0.18 + fraction * 0.78, "processing", f"Processed {frame_count} frames")
            finally:
                close = getattr(results, "close", None)
                if close is not None:
                    close()
    finally:
        capture.release()
        writer.release()

    if on_progress:
        on_progress(0.975, "encoding", "Encoding browser-compatible video")
    _transcode_browser_video(intermediate_video, output_video)
    elapsed = perf_counter() - started
    if on_progress:
        on_progress(0.99, "finalizing", "Saving traffic results")
    manifest["status"] = "tracking_complete"
    manifest["processing"] = {
        "stage": "vehicle_detection_and_tracking",
        "model": model_name,
        "tracker": "ByteTrack",
        "confidence_threshold": confidence,
        "device": device or "auto",
        "frame_stride": frame_stride,
        "max_frames": max_frames or None,
        "frames_processed": frame_count,
        "processing_seconds": round(elapsed, 3),
        "processing_fps": round(frame_count / elapsed, 3) if frame_count and elapsed > 0 else 0,
        "video_codec": "H.264 / AVC, yuv420p",
        "observations_written": observation_count,
        "unique_track_ids": len(unique_tracks),
        "line_count": {
            "line_normalized_xyxy": [line.x1, line.y1, line.x2, line.y2],
            "unique_tracks_crossed": len(line_counter.events),
            "directions": {
                "negative_to_positive": sum(e["direction"] == "negative_to_positive" for e in line_counter.events),
                "positive_to_negative": sum(e["direction"] == "positive_to_negative" for e in line_counter.events),
            },
        },
        "detection_observations_by_class": dict(counts),
        "outputs": {"annotated_video": output_video.name, "tracks": track_file.name, "crossings": "crossings.json"},
        "warnings": [
            "Detection observation counts are per frame, not unique vehicle counts.",
            "Unique track IDs can split or change after occlusion; use line crossing for robust counts.",
            "Speed estimation is not implemented in this analysis stage.",
        ],
    }
    (run_dir / "crossings.json").write_text(
        json.dumps({"line_normalized_xyxy": [line.x1, line.y1, line.x2, line.y2], "events": line_counter.events}, indent=2)
        + "\n",
        encoding="utf-8",
    )
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if on_progress:
        on_progress(1.0, "complete", "Analysis complete")
    return manifest_path
