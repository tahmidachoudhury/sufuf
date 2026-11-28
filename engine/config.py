"""Load and validate config.yaml."""
import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml


@dataclass
class CountingLine:
    # Two points in normalised coordinates (0..1), so the line survives a change of resolution.
    # "inside" is the side of the line, looking from the first point to the second, that counts as in.
    points: tuple[tuple[float, float], tuple[float, float]]
    inside: str = "left"

    def to_pixels(self, width, height):
        return [(round(x * (width - 1)), round(y * (height - 1))) for x, y in self.points]


@dataclass
class Config:
    source: int | str
    counting_line: CountingLine
    masjid_id: str
    camera_id: str
    api_url: str = ""
    api_key: str = ""
    detector: dict = field(default_factory=dict)
    tracker: dict = field(default_factory=dict)    # CentroidTracker settings
    counting: dict = field(default_factory=dict)   # LineCounter settings


def parse_source(value):
    """A webcam index stays an int; file paths and stream URLs stay strings."""
    if isinstance(value, bool) or (isinstance(value, float) and not value.is_integer()):
        raise ValueError("source must be a webcam index, file path or stream URL")
    if isinstance(value, (int, float)):
        return int(value)
    text = str(value).strip()
    try:
        return int(text)
    except ValueError:
        return text


def _is_point(p):
    return (isinstance(p, (list, tuple)) and len(p) == 2
            and all(isinstance(c, (int, float)) and not isinstance(c, bool) for c in p))


def load(path):
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise ValueError(f"{path} must be a YAML mapping")
    for section in ("counting_line", "api", "detector", "tracker", "counting"):
        if raw.get(section) is not None and not isinstance(raw[section], dict):
            raise ValueError(f"{section} in {path} must be a mapping of settings")

    line = raw.get("counting_line") or {}
    points = line.get("line")
    if not isinstance(points, list) or len(points) != 2 or not all(_is_point(p) for p in points):
        raise ValueError("counting_line.line must be two [x, y] points")
    if not all(0 <= c <= 1 for p in points for c in p):
        raise ValueError("counting_line.line points must be normalised to 0..1")
    if list(points[0]) == list(points[1]):
        raise ValueError("counting_line.line needs two different points")
    inside = line.get("inside", "left")
    if inside not in ("left", "right"):
        raise ValueError("counting_line.inside must be 'left' or 'right'")

    masjid_id = str(raw.get("masjid_id") or "").strip()
    camera_id = str(raw.get("camera_id") or "").strip()
    if not masjid_id or not camera_id:
        raise ValueError("masjid_id and camera_id are required")

    api = raw.get("api") or {}
    return Config(
        source=parse_source(raw.get("source", 0)),
        counting_line=CountingLine(points=tuple(tuple(p) for p in points), inside=inside),
        masjid_id=masjid_id,
        camera_id=camera_id,
        api_url=api.get("url") or "",
        # Keep the key out of the file where possible.
        api_key=os.environ.get("SUFUF_API_KEY") or api.get("key") or "",
        detector=raw.get("detector") or {},
        tracker=raw.get("tracker") or {},
        counting=raw.get("counting") or {},
    )
