"""Command line interface: eudr-check FILE [FILE ...]"""

from __future__ import annotations

import argparse
import json
import sys

from . import __version__
from .validator import fix_data, dumps, iter_reports, parse_text

COLORS = {"error": "\033[31m", "warning": "\033[33m", "info": "\033[36m", "ok": "\033[32m", "end": "\033[0m"}


def _c(kind: str, text: str, use: bool) -> str:
    return f"{COLORS[kind]}{text}{COLORS['end']}" if use else text


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="eudr-check",
        description="Validate GeoJSON plot files before uploading them to EUDR / TRACES.")
    ap.add_argument("files", nargs="+", help="GeoJSON file(s) to check")
    ap.add_argument("--format", choices=["text", "json"], default="text", help="output format")
    ap.add_argument("--quiet", action="store_true", help="hide info messages")
    ap.add_argument("--strict", action="store_true", help="treat warnings as errors (exit code 1)")
    ap.add_argument("--fix", metavar="OUT", help="write a repaired copy (closes rings, removes duplicates, corrects property names and quoted Area); one input file only")
    ap.add_argument("--no-color", action="store_true", help="disable colored output")
    ap.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    args = ap.parse_args(argv)

    if args.fix:
        if len(args.files) != 1:
            ap.error("--fix works with exactly one input file")
        try:
            with open(args.files[0], encoding="utf-8-sig") as fh:
                data = parse_text(fh.read())
        except (OSError, ValueError, RecursionError) as exc:
            print(f"Cannot fix {args.files[0]}: {exc}", file=sys.stderr)
            return 1
        fixed, changes = fix_data(data)
        with open(args.fix, "w", encoding="utf-8") as fh:
            fh.write(dumps(fixed))
        print(f"Wrote {args.fix} ({len(changes)} change(s))")
        for ch in changes:
            print(f"  - {ch}")
        args.files = [args.fix]

    reports = list(iter_reports(args.files))
    failed = any(not r.ok or (args.strict and r.warnings) for r in reports)

    if args.format == "json":
        print(json.dumps([r.to_dict() for r in reports], indent=2, ensure_ascii=False))
        return 1 if failed else 0

    color = sys.stdout.isatty() and not args.no_color
    for r in reports:
        status = _c("ok", "PASS", color) if r.ok else _c("error", "FAIL", color)
        print(f"{status} {r.source}: {r.features} feature(s), {r.points} point(s), "
              f"{r.polygons} polygon(s), polygon area ≈ {r.total_area_ha:.2f} ha, "
              f"{len(r.errors)} error(s), {len(r.warnings)} warning(s)")
        for i in r.issues:
            if args.quiet and i.level == "info":
                continue
            where = f" {i.path}" if i.path else ""
            print(f"  {_c(i.level, i.code, color)}{where}: {i.message}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
