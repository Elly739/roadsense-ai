"""Compare calibrated speed estimates with independent per-track references."""

from __future__ import annotations

import csv
import json
import math
import statistics
from pathlib import Path
from typing import Any


def evaluate_speed(manifest_path: Path, reference_csv: Path) -> dict[str, Any]:
    """Return MAE and signed bias for track IDs present in both input files.

    The reference CSV must contain ``track_id`` and ``reference_speed_kmh``.
    A row should represent one independently measured vehicle speed over the
    same road segment and time period as its RoadSense estimate.
    """
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    summary = manifest.get("processing", {}).get("speed_summary") or {}
    estimates = summary.get("vehicles") or []
    if not estimates:
        raise ValueError("manifest has no calibrated per-vehicle speed estimates")

    with reference_csv.open("r", encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        required = {"track_id", "reference_speed_kmh"}
        if not reader.fieldnames or not required.issubset(reader.fieldnames):
            raise ValueError("reference CSV needs columns: track_id,reference_speed_kmh")
        references: dict[int, float] = {}
        for row_number, row in enumerate(reader, start=2):
            try:
                track_id = int(row["track_id"])
                reference = float(row["reference_speed_kmh"])
            except (TypeError, ValueError) as exc:
                raise ValueError(f"invalid track ID or reference speed on CSV row {row_number}") from exc
            if not math.isfinite(reference) or reference < 0:
                raise ValueError(f"reference speed must be finite and non-negative on CSV row {row_number}")
            if track_id in references:
                raise ValueError(f"duplicate track_id {track_id} in reference CSV")
            references[track_id] = reference

    predicted = {int(row["track_id"]): float(row["speed_kmh"]) for row in estimates}
    matched = sorted(predicted.keys() & references.keys())
    if not matched:
        raise ValueError("no track IDs match between the speed estimates and reference CSV")

    errors = [predicted[track_id] - references[track_id] for track_id in matched]
    absolute_errors = [abs(error) for error in errors]
    return {
        "method": summary.get("method", "two_gate_average_segment_speed"),
        "distance_m": summary.get("distance_m"),
        "matched_vehicles": len(matched),
        "mean_absolute_error_kmh": round(statistics.mean(absolute_errors), 3),
        "bias_kmh": round(statistics.mean(errors), 3),
        "reference_only_track_ids": sorted(references.keys() - predicted.keys()),
        "estimate_only_track_ids": sorted(predicted.keys() - references.keys()),
        "comparisons": [
            {
                "track_id": track_id,
                "estimated_speed_kmh": predicted[track_id],
                "reference_speed_kmh": references[track_id],
                "error_kmh": round(predicted[track_id] - references[track_id], 3),
                "absolute_error_kmh": round(abs(predicted[track_id] - references[track_id]), 3),
            }
            for track_id in matched
        ],
        "caveat": "Accuracy applies only to matched reference vehicles and this clip/camera/calibration.",
    }
