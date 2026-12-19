"""Render the template with one or more preset answer files.

    python scripts/render.py                 # every preset into out/<preset>
    python scripts/render.py full minimal    # selected presets
    python scripts/render.py --out /tmp/x full

Uses the working tree (including uncommitted changes) via vcs_ref=HEAD, the
same way CI renders it.
"""

import argparse
import shutil
import sys
from pathlib import Path

import yaml
from copier import run_copy

ROOT = Path(__file__).resolve().parents[1]
PRESETS = ROOT / "presets"


def available_presets() -> list[str]:
    return sorted(p.stem for p in PRESETS.glob("*.yml"))


def render(preset: str, out_dir: Path) -> Path:
    answers = yaml.safe_load((PRESETS / f"{preset}.yml").read_text(encoding="utf-8"))
    dest = out_dir / preset
    if dest.exists():
        shutil.rmtree(dest)
    run_copy(
        str(ROOT),
        dest,
        data=answers,
        defaults=True,
        vcs_ref="HEAD",
        quiet=True,
        unsafe=False,
    )
    return dest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("presets", nargs="*", help=f"default: all of {available_presets()}")
    parser.add_argument("--out", type=Path, default=ROOT / "out")
    args = parser.parse_args(argv)

    presets = args.presets or available_presets()
    unknown = sorted(set(presets) - set(available_presets()))
    if unknown:
        parser.error(f"unknown preset(s): {', '.join(unknown)}")
    for preset in presets:
        print(f"rendered {preset} -> {render(preset, args.out)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
