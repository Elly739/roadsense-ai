"""Two-gate average segment speed estimates from tracked observations."""

from __future__ import annotations

import json
import statistics
from pathlib import Path
from typing import Any

from roadsense.counting import VirtualLine, VirtualLineCounter


def estimate_segment_speeds(
    tracks_path: Path,
    *,
    width: int,
    height: int,
    fps: float,
    distance_m: float,
    gate_a: tuple[float, float, float, float],
    gate_b: tuple[float, float, float, float],
    frame_stride: int,
) -> dict[str, Any]:
    """Estimate average speed between two measured gates for each track.

    Gate coordinates are normalized image-plane x1,y1,x2,y2. The physical
    distance must be measured along the travel direction between the gates.
    Times use original frame indices divided by the video's reported FPS.
    """
    if width < 1 or height < 1 or fps <= 0:
        raise ValueError("video dimensions and frame rate must be positive")
    if distance_m <= 0:
        raise ValueError("measured gate distance must be greater than zero")
    if frame_stride < 1:
        raise ValueError("frame_stride must be positive")
    line_a = VirtualLine.from_normalized(gate_a)
    line_b = VirtualLine.from_normalized(gate_b)
    counter_a = VirtualLineCounter(line_a)
    counter_b = VirtualLineCounter(line_b)

    with tracks_path.open("r", encoding="utf-8") as source:
        for line in source:
            if not line.strip():
                continue
            observation = json.loads(line)
            track_id = observation.get("track_id")
            if track_id is None:
                continue
            x1, _, x2, y2 = observation["bbox_xyxy_px"]
            point = ((x1 + x2) / 2.0, y2)
            common = {
                "track_id": int(track_id),
                "point_px": point,
                "class_name": observation["class_name"],
                "frame_index": int(observation["frame_index"]),
                "width": width,
                "height": height,
            }
            counter_a.update(**common)
            counter_b.update(**common)

    a_by_id = {event["track_id"]: event for event in counter_a.events}
    b_by_id = {event["track_id"]: event for event in counter_b.events}
    speeds: list[dict[str, Any]] = []
    rejected = 0
    for track_id in sorted(a_by_id.keys() & b_by_id.keys()):
        event_a = a_by_id[track_id]
        event_b = b_by_id[track_id]
        frame_delta = abs(event_b["frame_index"] - event_a["frame_index"])
        elapsed_seconds = frame_delta / fps
        if elapsed_seconds <= 0:
            rejected += 1
            continue
        speed_kmh = (distance_m / elapsed_seconds) * 3.6
        if speed_kmh > 250:
            rejected += 1
            continue
        speeds.append(
            {
                "track_id": track_id,
                "class_name": event_a["class_name"],
                "speed_kmh": round(speed_kmh, 2),
                "elapsed_seconds": round(elapsed_seconds, 3),
                "direction": "gate_a_to_gate_b" if event_a["frame_index"] < event_b["frame_index"] else "gate_b_to_gate_a",
                "gate_a_frame": event_a["frame_index"],
                "gate_b_frame": event_b["frame_index"],
            }
        )

    values = [row["speed_kmh"] for row in speeds]
    matched_track_ids = a_by_id.keys() & b_by_id.keys()
    return {
        "method": "two_gate_average_segment_speed",
        "distance_m": round(distance_m, 3),
        "average_kmh": round(statistics.mean(values), 2) if values else None,
        "median_kmh": round(statistics.median(values), 2) if values else None,
        "max_kmh": round(max(values), 2) if values else None,
        "sample_count": len(values),
        "gate_a_crossings": len(a_by_id),
        "gate_b_crossings": len(b_by_id),
        "tracks_crossing_both_gates": len(matched_track_ids),
        "rejected_track_pairs": rejected,
        "frame_stride": frame_stride,
        "timestamp_basis": "original_frame_index / reported_fps",
        "quality_note": (
            "Frame sampling is sparse; speed uncertainty is higher. Re-run with frame stride 1."
            if frame_stride > 1
            else "Segment speeds use the video's reported frame rate; variable-frame-rate timestamps are not yet supported."
        ),
        "vehicles": speeds,
    }
