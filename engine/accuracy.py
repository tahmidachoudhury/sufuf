"""Run the engine headless over the test clips and compare its counts with the hand counts.

    python -m engine.accuracy --clips PATH/TO/clips [--config engine/config.yaml] [--markdown docs/accuracy.md]

The clips folder holds the videos and `ground_truth.csv` with the columns
`clip,in_count,out_count,notes` (see #5). Each doorway has its own counting line, so a
`<clip name>.yaml` next to a clip is used as that clip's config instead of `--config`.

Net error per clip is |predicted net - true net| as a share of the true crossings (in + out),
so a clip where as many people leave as arrive still has a meaningful error. The overall error
is the sum of the per-clip net errors over all true crossings. Targets: 10% per clip, 5% overall.
Exits 1 when a target is missed, so it can gate a tuning run.
"""
import argparse
import csv
import dataclasses
import logging
import sys
from pathlib import Path

from engine import config as config_mod
import engine.__main__ as engine_main
from engine.__main__ import run

CLIP_TARGET = 0.10
OVERALL_TARGET = 0.05


@dataclasses.dataclass
class ClipResult:
    clip: str
    true_in: int
    true_out: int
    pred_in: int
    pred_out: int

    @property
    def crossings(self):
        return self.true_in + self.true_out

    @property
    def net_error(self):
        return abs((self.pred_in - self.pred_out) - (self.true_in - self.true_out))

    @property
    def net_error_pct(self):
        return self.net_error / self.crossings if self.crossings else float(self.net_error > 0)


def read_ground_truth(path):
    # utf-8-sig: Excel on Windows saves CSV with a byte-order mark.
    with open(path, newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        missing = {"clip", "in_count", "out_count"} - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"{path} is missing the columns: {', '.join(sorted(missing))}")
        rows = [(row["clip"].strip(), int(row["in_count"]), int(row["out_count"]))
                for row in reader if (row["clip"] or "").strip()]
    if not rows:
        raise ValueError(f"{path} lists no clips")
    return rows


def evaluate(clips_dir, default_config, detect=None):
    """`detect` overrides the detector for every clip; by default each clip's config builds one,
    and clips with the same detector settings share it so the model loads once."""
    clips_dir = Path(clips_dir)
    results = []
    detectors = {}
    for clip, true_in, true_out in read_ground_truth(clips_dir / "ground_truth.csv"):
        path = clips_dir / clip
        if not path.is_file():
            raise ValueError(f"clip listed in ground_truth.csv not found: {path}")
        own = path.with_suffix(".yaml")
        try:
            cfg = config_mod.load(own) if own.exists() else default_config
            clip_detect = detect
            if clip_detect is None:
                key = repr(sorted((k, v) for k, v in cfg.detector.items() if k != "every_n"))
                if key not in detectors:
                    detectors[key] = engine_main.load_detector(cfg.detector)
                clip_detect = detectors[key]
            counts = run(dataclasses.replace(cfg, source=str(path)), detect=clip_detect).counts
        except (RuntimeError, ValueError, TypeError, OSError) as e:
            raise RuntimeError(f"{clip}: {e}") from e
        results.append(ClipResult(clip, true_in, true_out, counts["in"], counts["out"]))
    return results


def overall_error(results):
    crossings = sum(r.crossings for r in results)
    errors = sum(r.net_error for r in results)
    return errors / crossings if crossings else float(errors > 0)


def passed(results):
    return bool(results) and all(r.net_error_pct <= CLIP_TARGET for r in results) \
        and overall_error(results) <= OVERALL_TARGET


def table(results):
    rows = ["| Clip | In (true / pred) | Out (true / pred) | Net (true / pred) | Net error | Within 10% |",
            "|---|---|---|---|---|---|"]
    for r in results:
        rows.append(f"| {r.clip} | {r.true_in} / {r.pred_in} | {r.true_out} / {r.pred_out} "
                    f"| {r.true_in - r.true_out} / {r.pred_in - r.pred_out} | {r.net_error_pct:.1%} "
                    f"| {'yes' if r.net_error_pct <= CLIP_TARGET else 'no'} |")
    overall = overall_error(results)
    rows.append(f"\nOverall net error: {overall:.1%} (target {OVERALL_TARGET:.0%}). "
                f"{'All targets met.' if passed(results) else 'Targets not met.'}")
    return "\n".join(rows)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m engine.accuracy", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--clips", required=True, help="folder with the clips and ground_truth.csv")
    parser.add_argument("--config", default="engine/config.yaml")
    parser.add_argument("--markdown", help="also write the results table to this file")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")

    try:
        results = evaluate(args.clips, config_mod.load(args.config))
    except (RuntimeError, ValueError, TypeError, OSError) as e:
        logging.error("%s", e)
        sys.exit(1)
    report = table(results)
    print(report)
    if args.markdown:
        Path(args.markdown).write_text("# Accuracy results\n\n" + report + "\n", encoding="utf-8")
    sys.exit(0 if passed(results) else 1)


if __name__ == "__main__":
    main()
