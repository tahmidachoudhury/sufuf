"""Load and validate config.yaml."""
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

# The counting_line key and every indented or blank line under it, up to the next top-level line.
_LINE_BLOCK = re.compile(r"^counting_line:[^\n]*\n(?:(?:[ \t]+[^\n]*|[ \t]*)\n)*", re.MULTILINE)


def save_counting_line(path, line):
    """Write a calibrated line, {"line": [[x1, y1], [x2, y2]], "inside": ...}, into config.yaml.

    Only the counting_line block is replaced (comments inside it go too); the rest of the
    file, comments included, stays as it is. The file is swapped in whole, so a crash part way
    through never leaves a truncated config.
    """
    (x1, y1), (x2, y2) = line["line"]
    block = (f"counting_line:\n  line: [[{x1:.4f}, {y1:.4f}], [{x2:.4f}, {y2:.4f}]]\n"
             f"  inside: {line['inside']}\n\n")
    path = Path(path)
    text = path.read_text(encoding="utf-8")
    if not text.endswith("\n"):
        text += "\n"
    if _LINE_BLOCK.search(text):
        text = _LINE_BLOCK.sub(lambda _m: block, text, count=1)
    else:
        text = text.rstrip("\n") + "\n\n" + block
    load_text = yaml.safe_load(text)   # refuse to write a file that no longer parses
    if not isinstance(load_text, dict) or load_text.get("counting_line", {}).get("inside") != line["inside"]:
        raise ValueError(f"could not update counting_line in {path}")
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def read_yaml(path):
    """The file's YAML. A syntax error names the line but never quotes it: the line may hold a
    stream URL with its password, and the message ends up on screen (#17)."""
    try:
        return yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as error:
        mark = getattr(error, "problem_mark", None)
        where = f" near line {mark.line + 1}" if mark else ""
        raise ValueError(f"{path} is not valid YAML{where}: check its quotes and indentation") from None


def load_source(path):
    """Only the video source, for calibrating a config that has no valid counting line yet."""
    raw = read_yaml(path)
    if not isinstance(raw, dict):
        raise ValueError(f"{path} must be a YAML mapping")
    return parse_source(raw.get("source", 0))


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


def parse_counting_line(line):
    """The counting_line section, checked: two different points in 0..1 and an inside side."""
    if not isinstance(line, dict):
        raise ValueError("counting_line must be a mapping of settings")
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
    return CountingLine(points=tuple(tuple(p) for p in points), inside=inside)


def load(path):
    raw = read_yaml(path)
    if not isinstance(raw, dict):
        raise ValueError(f"{path} must be a YAML mapping")
    for section in ("counting_line", "api", "detector", "tracker", "counting"):
        if raw.get(section) is not None and not isinstance(raw[section], dict):
            raise ValueError(f"{section} in {path} must be a mapping of settings")

    counting_line = parse_counting_line(raw.get("counting_line") or {})

    masjid_id = str(raw.get("masjid_id") or "").strip()
    camera_id = str(raw.get("camera_id") or "").strip()
    if not masjid_id or not camera_id:
        raise ValueError("masjid_id and camera_id are required")

    api = raw.get("api") or {}
    return Config(
        source=parse_source(raw.get("source", 0)),
        counting_line=counting_line,
        masjid_id=masjid_id,
        camera_id=camera_id,
        api_url=api.get("url") or "",
        # Keep the key out of the file where possible.
        api_key=os.environ.get("SUFUF_API_KEY") or api.get("key") or "",
        detector=raw.get("detector") or {},
        tracker=raw.get("tracker") or {},
        counting=raw.get("counting") or {},
    )
