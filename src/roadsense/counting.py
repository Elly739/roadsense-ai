"""Image-plane virtual line counting for tracked vehicles."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class VirtualLine:
    """A directed line defined by normalized (x, y) endpoints."""

    x1: float
    y1: float
    x2: float
    y2: float

    @classmethod
    def from_normalized(cls, values: tuple[float, float, float, float]) -> "VirtualLine":
        if len(values) != 4 or any(value < 0.0 or value > 1.0 for value in values):
            raise ValueError("count line requires four normalized coordinates between 0 and 1")
        if values[0] == values[2] and values[1] == values[3]:
            raise ValueError("count line endpoints must be different")
        return cls(*values)

    def pixels(self, width: int, height: int) -> tuple[tuple[int, int], tuple[int, int]]:
        return (
            (round(self.x1 * (width - 1)), round(self.y1 * (height - 1))),
            (round(self.x2 * (width - 1)), round(self.y2 * (height - 1))),
        )


class VirtualLineCounter:
    """Count the first valid tracked-object crossing of a finite image line."""

    def __init__(self, line: VirtualLine) -> None:
        self.line = line
        self._last: dict[int, tuple[float, float, float, int]] = {}
        self._counted: set[int] = set()
        self.events: list[dict[str, Any]] = []

    def update(
        self,
        *,
        track_id: int | None,
        point_px: tuple[float, float],
        class_name: str,
        frame_index: int,
        width: int,
        height: int,
    ) -> dict[str, Any] | None:
        if track_id is None:
            return None
        if track_id in self._counted:
            return None

        (ax, ay), (bx, by) = self.line.pixels(width, height)
        px, py = point_px
        side = (bx - ax) * (py - ay) - (by - ay) * (px - ax)
        previous = self._last.get(track_id)
        self._last[track_id] = (px, py, side, frame_index)
        if previous is None:
            return None

        old_x, old_y, old_side, old_frame = previous
        if old_side == 0 or side == 0 or (old_side > 0) == (side > 0):
            return None

        ratio = old_side / (old_side - side)
        cross_x = old_x + ratio * (px - old_x)
        cross_y = old_y + ratio * (py - old_y)
        line_dx, line_dy = bx - ax, by - ay
        line_len_squared = line_dx * line_dx + line_dy * line_dy
        line_position = ((cross_x - ax) * line_dx + (cross_y - ay) * line_dy) / line_len_squared
        if not 0.0 <= line_position <= 1.0:
            return None

        event = {
            "track_id": track_id,
            "class_name": class_name,
            "direction": "negative_to_positive" if side > old_side else "positive_to_negative",
            "frame_index": frame_index,
            "previous_frame_index": old_frame,
            "crossing_point_px": [round(cross_x, 2), round(cross_y, 2)],
        }
        self._counted.add(track_id)
        self.events.append(event)
        return event
