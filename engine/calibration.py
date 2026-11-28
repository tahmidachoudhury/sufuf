"""Doorway counting-line calibration and coordinate helpers."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from math import isfinite
from typing import Any, Sequence

NormalizedPoint = tuple[float, float]
PixelPoint = tuple[int, int]


class InsideSide(str, Enum):
    """The side of a directed counting line that is inside the masjid."""

    LEFT = "left"
    RIGHT = "right"


@dataclass(frozen=True)
class CountingLine:
    """A directed doorway line stored independently of frame resolution.

    ``start`` and ``end`` use normalized image coordinates, with both axes in
    the inclusive range 0 to 1. Left and right are viewed in the direction of
    the arrow from ``start`` to ``end``.
    """

    start: NormalizedPoint
    end: NormalizedPoint
    inside: InsideSide

    def __post_init__(self) -> None:
        start = _validate_normalized_point(self.start, "start")
        end = _validate_normalized_point(self.end, "end")
        if start == end:
            raise ValueError("the counting-line points must be distinct")

        try:
            inside = InsideSide(self.inside)
        except (TypeError, ValueError) as error:
            raise ValueError("inside must be 'left' or 'right'") from error

        object.__setattr__(self, "start", start)
        object.__setattr__(self, "end", end)
        object.__setattr__(self, "inside", inside)

    @classmethod
    def from_pixels(
        cls,
        start: Sequence[int | float],
        end: Sequence[int | float],
        width: int,
        height: int,
        inside: InsideSide | str,
    ) -> CountingLine:
        """Create a normalized line from pixel coordinates."""

        _validate_frame_size(width, height)
        pixel_start = _validate_pixel_point(start, width, height, "start")
        pixel_end = _validate_pixel_point(end, width, height, "end")
        return cls(
            start=(pixel_start[0] / (width - 1), pixel_start[1] / (height - 1)),
            end=(pixel_end[0] / (width - 1), pixel_end[1] / (height - 1)),
            inside=InsideSide(inside),
        )

    def to_pixels(self, width: int, height: int) -> tuple[PixelPoint, PixelPoint]:
        """Scale the normalized endpoints to a frame's pixel coordinates."""

        _validate_frame_size(width, height)
        return (
            _normalized_to_pixel(self.start, width, height),
            _normalized_to_pixel(self.end, width, height),
        )

    @classmethod
    def from_config(cls, config: Mapping[str, object]) -> CountingLine:
        """Create a counting line from its configuration mapping."""

        if not isinstance(config, Mapping):
            raise ValueError("counting-line config must be a mapping")
        if "line" not in config or "inside" not in config:
            raise ValueError("counting-line config requires 'line' and 'inside'")

        line = config["line"]
        if (
            not isinstance(line, Sequence)
            or isinstance(line, (str, bytes))
            or len(line) != 2
        ):
            raise ValueError("config 'line' must contain exactly two points")

        return cls(line[0], line[1], config["inside"])

    def to_config(self) -> dict[str, object]:
        """Return the documented configuration mapping for this line."""

        return {
            "line": [list(self.start), list(self.end)],
            "inside": self.inside.value,
        }

    def signed_side(self, point: Sequence[int | float]) -> float:
        """Return a positive value on the visual left of the directed line.

        Image coordinates grow down the screen, so this calculation accounts
        for the inverted vertical axis. A negative value is on the right and
        zero is on the line.
        """

        candidate = _validate_normalized_point(point, "point")
        line_x = self.end[0] - self.start[0]
        line_y = self.end[1] - self.start[1]
        point_x = candidate[0] - self.start[0]
        point_y = candidate[1] - self.start[1]
        return line_y * point_x - line_x * point_y

    def side_of(
        self,
        point: Sequence[int | float],
        tolerance: float = 1e-9,
    ) -> InsideSide | None:
        """Classify a point as left, right, or on the counting line."""

        if tolerance < 0 or not isfinite(tolerance):
            raise ValueError("tolerance must be a finite non-negative number")

        signed_distance = self.signed_side(point)
        if signed_distance > tolerance:
            return InsideSide.LEFT
        if signed_distance < -tolerance:
            return InsideSide.RIGHT
        return None

    def is_inside(
        self,
        point: Sequence[int | float],
        tolerance: float = 1e-9,
    ) -> bool:
        """Return whether a point is strictly on the configured inside side."""

        return self.side_of(point, tolerance) == self.inside


def calibrate_frame(
    frame: Any,
    window_name: str = "Sufuf doorway calibration",
) -> CountingLine | None:
    """Interactively calibrate a line on one OpenCV frame.

    The operator clicks the start and end points, then presses ``L`` or ``R``
    to choose the inside side relative to the displayed arrow. ``C`` clears
    the selection and Escape cancels. OpenCV is imported only when this
    function is called, so the pure coordinate helpers do not require it.
    """

    try:
        import cv2
    except ImportError as error:
        raise RuntimeError("OpenCV is required for interactive calibration") from error

    if frame is None or not hasattr(frame, "shape") or len(frame.shape) < 2:
        raise ValueError("frame must be a valid OpenCV image")

    height, width = frame.shape[:2]
    _validate_frame_size(width, height)
    selected_points: list[PixelPoint] = []

    def record_click(event: int, x: int, y: int, flags: int, parameter: Any) -> None:
        del flags, parameter
        if event != cv2.EVENT_LBUTTONDOWN:
            return
        if len(selected_points) == 2:
            selected_points.clear()
        selected_points.append((x, y))

    cv2.namedWindow(window_name)
    cv2.setMouseCallback(window_name, record_click)
    try:
        while True:
            display = frame.copy()
            _draw_calibration_overlay(cv2, display, selected_points)
            cv2.imshow(window_name, display)
            key = cv2.waitKey(20) & 0xFF

            if key == 27:
                return None
            # Closing the window with its X button cancels. Otherwise imshow reopens it
            # with no click handler attached.
            if (hasattr(cv2, "getWindowProperty")
                    and cv2.getWindowProperty(window_name, cv2.WND_PROP_VISIBLE) < 1):
                return None
            if key in (ord("c"), ord("C")):
                selected_points.clear()
                continue
            if len(selected_points) != 2:
                continue
            if key in (ord("l"), ord("L")):
                inside = InsideSide.LEFT
            elif key in (ord("r"), ord("R")):
                inside = InsideSide.RIGHT
            else:
                continue

            return CountingLine.from_pixels(
                selected_points[0],
                selected_points[1],
                width,
                height,
                inside,
            )
    finally:
        try:
            cv2.destroyWindow(window_name)
        except Exception:   # already closed by the operator
            pass


def _draw_calibration_overlay(
    cv2: Any,
    frame: Any,
    selected_points: Sequence[PixelPoint],
) -> None:
    text_colour = (255, 255, 255)
    line_colour = (0, 255, 255)
    font = cv2.FONT_HERSHEY_SIMPLEX

    if len(selected_points) < 2:
        instruction = "Click the start and end of the counting line"
    else:
        instruction = "Press L or R for the inside side; C resets; Esc cancels"

    cv2.putText(frame, instruction, (12, 28), font, 0.6, text_colour, 2)
    for index, point in enumerate(selected_points, start=1):
        cv2.circle(frame, point, 5, line_colour, -1)
        cv2.putText(frame, str(index), (point[0] + 8, point[1] - 8), font, 0.5, line_colour, 1)

    if len(selected_points) != 2:
        return

    start, end = selected_points
    cv2.arrowedLine(frame, start, end, line_colour, 2, tipLength=0.03)
    midpoint_x = (start[0] + end[0]) // 2
    midpoint_y = (start[1] + end[1]) // 2
    line_x = end[0] - start[0]
    line_y = end[1] - start[1]
    length = max((line_x * line_x + line_y * line_y) ** 0.5, 1.0)
    left_offset = (int(line_y * 35 / length), int(-line_x * 35 / length))
    cv2.putText(
        frame,
        "L",
        (midpoint_x + left_offset[0], midpoint_y + left_offset[1]),
        font,
        0.8,
        line_colour,
        2,
    )
    cv2.putText(
        frame,
        "R",
        (midpoint_x - left_offset[0], midpoint_y - left_offset[1]),
        font,
        0.8,
        line_colour,
        2,
    )


def _validate_normalized_point(
    point: Sequence[int | float],
    name: str,
) -> NormalizedPoint:
    if (
        not isinstance(point, Sequence)
        or isinstance(point, (str, bytes))
        or len(point) != 2
    ):
        raise ValueError(f"{name} must contain exactly two coordinates")
    try:
        x = float(point[0])
        y = float(point[1])
    except (TypeError, ValueError) as error:
        raise ValueError(f"{name} coordinates must be numbers") from error
    if not isfinite(x) or not isfinite(y):
        raise ValueError(f"{name} coordinates must be finite")
    if not 0.0 <= x <= 1.0 or not 0.0 <= y <= 1.0:
        raise ValueError(f"{name} coordinates must be between 0 and 1")
    return x, y


def _validate_pixel_point(
    point: Sequence[int | float],
    width: int,
    height: int,
    name: str,
) -> PixelPoint:
    if (
        not isinstance(point, Sequence)
        or isinstance(point, (str, bytes))
        or len(point) != 2
    ):
        raise ValueError(f"{name} must contain exactly two coordinates")
    try:
        x = float(point[0])
        y = float(point[1])
    except (TypeError, ValueError) as error:
        raise ValueError(f"{name} coordinates must be numbers") from error
    if not isfinite(x) or not isfinite(y):
        raise ValueError(f"{name} coordinates must be finite")
    if not 0.0 <= x <= width - 1 or not 0.0 <= y <= height - 1:
        raise ValueError(f"{name} coordinates must be inside the frame")
    return round(x), round(y)


def _normalized_to_pixel(
    point: NormalizedPoint,
    width: int,
    height: int,
) -> PixelPoint:
    return round(point[0] * (width - 1)), round(point[1] * (height - 1))


def _validate_frame_size(width: int, height: int) -> None:
    if width < 2 or height < 2:
        raise ValueError("frame width and height must both be at least 2 pixels")
