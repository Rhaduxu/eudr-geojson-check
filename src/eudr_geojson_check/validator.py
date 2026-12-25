"""Core validation logic for EUDR geolocation GeoJSON files.

Pure Python, no third-party dependencies.

Rules implemented (see README for sources):
  E001 invalid JSON
  E002 top level is not a FeatureCollection
  E003 feature has no geometry / invalid feature
  E004 geometry type not accepted (allowed: Point, MultiPoint, Polygon, MultiPolygon)
  E005 coordinate is not a [longitude, latitude] number pair
  E006 coordinate out of WGS84 range
  E007 fewer than 6 decimal digits
  E008 polygon ring not closed
  E009 polygon ring has fewer than 4 positions
  E010 polygon ring has zero area (degenerate)
  E011 polygon ring self-intersects
  E012 point declares an Area above 4 ha (a polygon is required)
  E013 empty FeatureCollection
  E014 polygon has a hole (inner ring)
  E015 Area is not a number (TRACES reads "3" as 0)
  E016 ProducerCountry is not an ISO 3166-1 alpha-2 code
  W001 latitude/longitude look swapped
  W002 consecutive duplicate positions after rounding to 6 decimals
  W003 point without Area property (TRACES defaults to 4 ha)
  W004 duplicate geometry in file
  W005 file larger than the reported 25 MB DDS limit
  W006 ring too large for self-intersection check (skipped)
  W007 property name differs from a TRACES name only by letter case (TRACES ignores it)
  I001 polygon area summary
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field, asdict
from decimal import Decimal
from typing import Any, Iterable

ALLOWED_GEOMETRIES = {"Point", "MultiPoint", "Polygon", "MultiPolygon"}
MIN_DECIMALS = 6
POINT_MAX_HA = Decimal("4")
SIZE_LIMIT_BYTES = 25 * 1024 * 1024
EARTH_RADIUS_M = 6378137.0
SELF_INTERSECTION_MAX_VERTICES = 3000
TRACES_PROPERTIES = ("ProducerName", "ProducerCountry", "ProductionPlace", "Area")
_TRACES_BY_LOWER = {name.lower(): name for name in TRACES_PROPERTIES}
_PLAIN_NUMBER = re.compile(r"(0|[1-9][0-9]*)(\.[0-9]+)?")
# ISO 3166-1 alpha-2, plus XK (Kosovo), the user-assigned code the EU uses.
COUNTRY_CODES = frozenset("""
AD AE AF AG AI AL AM AO AQ AR AS AT AU AW AX AZ BA BB BD BE BF BG BH BI BJ BL BM BN BO BQ BR BS BT BV BW BY BZ
CA CC CD CF CG CH CI CK CL CM CN CO CR CU CV CW CX CY CZ DE DJ DK DM DO DZ EC EE EG EH ER ES ET FI FJ FK FM FO FR
GA GB GD GE GF GG GH GI GL GM GN GP GQ GR GS GT GU GW GY HK HM HN HR HT HU ID IE IL IM IN IO IQ IR IS IT JE JM JO JP
KE KG KH KI KM KN KP KR KW KY KZ LA LB LC LI LK LR LS LT LU LV LY MA MC MD ME MF MG MH MK ML MM MN MO MP MQ MR MS MT
MU MV MW MX MY MZ NA NC NE NF NG NI NL NO NP NR NU NZ OM PA PE PF PG PH PK PL PM PN PR PS PT PW PY QA RE RO RS RU RW
SA SB SC SD SE SG SH SI SJ SK SL SM SN SO SR SS ST SV SX SY SZ TC TD TF TG TH TJ TK TL TM TN TO TR TT TV TW TZ
UA UG UM US UY UZ VA VC VE VG VI VN VU WF WS YE YT ZA ZM ZW
XK
""".split())


@dataclass
class Issue:
    code: str
    level: str  # "error" | "warning" | "info"
    message: str
    feature: int | None = None
    path: str | None = None

    def to_dict(self) -> dict:
        return {k: v for k, v in asdict(self).items() if v is not None}


@dataclass
class Report:
    source: str
    features: int = 0
    points: int = 0
    polygons: int = 0
    total_area_ha: float = 0.0
    issues: list[Issue] = field(default_factory=list)

    @property
    def errors(self) -> list[Issue]:
        return [i for i in self.issues if i.level == "error"]

    @property
    def warnings(self) -> list[Issue]:
        return [i for i in self.issues if i.level == "warning"]

    @property
    def ok(self) -> bool:
        return not self.errors

    def to_dict(self) -> dict:
        return {
            "source": self.source,
            "ok": self.ok,
            "features": self.features,
            "points": self.points,
            "polygons": self.polygons,
            "total_polygon_area_ha": round(self.total_area_ha, 4),
            "errors": len(self.errors),
            "warnings": len(self.warnings),
            "issues": [i.to_dict() for i in self.issues],
        }


# ---------------------------------------------------------------- helpers

def _decimals(value: Any) -> int:
    if isinstance(value, Decimal):
        exp = value.as_tuple().exponent
        return -exp if isinstance(exp, int) and exp < 0 else 0
    return 0


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, Decimal)) and not isinstance(value, bool)


def ring_area_m2(ring: list[tuple[float, float]]) -> float:
    """Approximate geodesic area of a closed lon/lat ring (spherical formula)."""
    if len(ring) < 4:
        return 0.0
    total = 0.0
    for (lon1, lat1), (lon2, lat2) in zip(ring, ring[1:]):
        total += math.radians(lon2 - lon1) * (
            2 + math.sin(math.radians(lat1)) + math.sin(math.radians(lat2))
        )
    return abs(total * EARTH_RADIUS_M ** 2 / 2.0)


def _orient(a, b, c) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _on_segment(a, b, c) -> bool:
    return (min(a[0], b[0]) <= c[0] <= max(a[0], b[0])
            and min(a[1], b[1]) <= c[1] <= max(a[1], b[1]))


def _segments_intersect(p1, p2, p3, p4) -> bool:
    d1, d2 = _orient(p3, p4, p1), _orient(p3, p4, p2)
    d3, d4 = _orient(p1, p2, p3), _orient(p1, p2, p4)
    if ((d1 > 0) != (d2 > 0)) and ((d3 > 0) != (d4 > 0)) and d1 and d2 and d3 and d4:
        return True
    if d1 == 0 and _on_segment(p3, p4, p1):
        return True
    if d2 == 0 and _on_segment(p3, p4, p2):
        return True
    if d3 == 0 and _on_segment(p1, p2, p3):
        return True
    if d4 == 0 and _on_segment(p1, p2, p4):
        return True
    return False


def ring_self_intersects(ring: list[tuple[float, float]]) -> bool:
    """True if a closed ring crosses or touches itself (non-adjacent edges)."""
    segs = list(zip(ring, ring[1:]))
    n = len(segs)
    for i in range(n):
        for j in range(i + 1, n):
            if j == i + 1 or (i == 0 and j == n - 1):
                continue  # adjacent edges share a vertex by design
            if _segments_intersect(*segs[i], *segs[j]):
                return True
    return False


# ---------------------------------------------------------------- validator

class _Ctx:
    def __init__(self, report: Report):
        self.report = report
        self.feature: int | None = None
        self.seen_geoms: dict[str, int] = {}

    def add(self, code: str, level: str, message: str, path: str | None = None):
        self.report.issues.append(Issue(code, level, message, self.feature, path))


def _check_position(ctx: _Ctx, pos: Any, path: str) -> tuple[float, float] | None:
    if (not isinstance(pos, list) or len(pos) < 2
            or not _is_number(pos[0]) or not _is_number(pos[1])):
        ctx.add("E005", "error", "Coordinate must be a [longitude, latitude] number pair.", path)
        return None
    lon, lat = pos[0], pos[1]
    flon, flat = float(lon), float(lat)
    if not (-180 <= flon <= 180) or not (-90 <= flat <= 90):
        if -90 <= flon <= 90 and -180 <= flat <= 180:
            ctx.add("W001", "warning",
                    f"[{lon}, {lat}] looks like [latitude, longitude]. GeoJSON needs longitude first.",
                    path)
        ctx.add("E006", "error", f"Coordinate [{lon}, {lat}] is outside WGS84 range.", path)
        return None
    for name, val in (("longitude", lon), ("latitude", lat)):
        if _decimals(val) < MIN_DECIMALS:
            ctx.add("E007", "error",
                    f"{name} {val} has {_decimals(val)} decimal digits; EUDR requires at least {MIN_DECIMALS}.",
                    path)
    return (flon, flat)


def _check_ring(ctx: _Ctx, ring: Any, path: str) -> list[tuple[float, float]] | None:
    if not isinstance(ring, list):
        ctx.add("E005", "error", "Polygon ring must be a list of positions.", path)
        return None
    pts = []
    for k, pos in enumerate(ring):
        p = _check_position(ctx, pos, f"{path}[{k}]")
        if p is None:
            return None
        pts.append(p)
    if len(pts) < 4:
        ctx.add("E009", "error", f"Ring has {len(pts)} positions; at least 4 (first = last) are required.", path)
        return None
    if pts[0] != pts[-1]:
        ctx.add("E008", "error", "Ring is not closed: first and last positions must be identical.", path)
        return None
    rounded = [(round(x, 6), round(y, 6)) for x, y in pts]
    dups = sum(1 for a, b in zip(rounded, rounded[1:]) if a == b)
    if dups:
        ctx.add("W002", "warning",
                f"{dups} consecutive duplicate position(s) after rounding to 6 decimals (TRACES stores 6).",
                path)
    if len(pts) > SELF_INTERSECTION_MAX_VERTICES:
        ctx.add("W006", "warning",
                f"Ring has {len(pts)} vertices; self-intersection check skipped (limit {SELF_INTERSECTION_MAX_VERTICES}).",
                path)
    else:
        clean = [rounded[0]] + [b for a, b in zip(rounded, rounded[1:]) if a != b]
        if len(clean) >= 4 and ring_self_intersects(clean):
            ctx.add("E011", "error", "Ring self-intersects (edges cross or touch).", path)
            return None
    if ring_area_m2(pts) == 0:
        ctx.add("E010", "error", "Ring has zero area (all points on a line or identical).", path)
        return None
    return pts


def _check_polygon(ctx: _Ctx, coords: Any, path: str) -> float:
    if not isinstance(coords, list) or not coords:
        ctx.add("E005", "error", "Polygon must contain at least one ring.", path)
        return 0.0
    if len(coords) > 1:
        ctx.add("E014", "error",
                f"Polygon has {len(coords) - 1} hole(s) (inner rings). TRACES does not support holes; "
                "split the plot into polygons without holes.", path)
    area = 0.0
    for r, ring in enumerate(coords):
        pts = _check_ring(ctx, ring, f"{path}[{r}]")
        if pts is None:
            continue
        a = ring_area_m2(pts)
        area += a if r == 0 else -a  # holes subtract
    ctx.report.polygons += 1
    return max(area, 0.0) / 10_000.0


def _misspelled_properties(props: dict) -> dict[str, str]:
    """Map wrongly cased property names to the TRACES spelling, when that one is absent."""
    found: dict[str, str] = {}
    for key in props:
        right = _TRACES_BY_LOWER.get(key.lower())
        if right and right != key and right not in props and right not in found.values():
            found[key] = right
    return found


def _check_properties(ctx: _Ctx, props: dict, path: str) -> None:
    for key, right in _misspelled_properties(props).items():
        ctx.add("W007", "warning",
                f"Property '{key}' is ignored by TRACES: names are case-sensitive, use '{right}'.", path)
    area = props.get("Area")
    if area is not None and not _is_number(area):
        ctx.add("E015", "error",
                f"Area must be a number, got {json.dumps(area, default=str, ensure_ascii=False)}. "
                'TRACES reads a quoted value such as "3" as 0.', f"{path}.Area")
    country = props.get("ProducerCountry")
    if country is not None and (not isinstance(country, str) or country not in COUNTRY_CODES):
        ctx.add("E016", "error",
                f"ProducerCountry {json.dumps(country, default=str, ensure_ascii=False)} is not a two-letter "
                "ISO 3166-1 code in capitals (for example BR, CM, CI).", f"{path}.ProducerCountry")


def _check_geometry(ctx: _Ctx, geom: Any, props: dict, path: str) -> None:
    if not isinstance(geom, dict) or "type" not in geom:
        ctx.add("E003", "error", "Feature has no valid geometry.", path)
        return
    gtype = geom.get("type")
    coords = geom.get("coordinates")
    if gtype not in ALLOWED_GEOMETRIES:
        ctx.add("E004", "error",
                f"Geometry type '{gtype}' is not accepted. Use Point, MultiPoint, Polygon or MultiPolygon.",
                path)
        return

    key = json.dumps(coords, default=str, sort_keys=True)
    if key in ctx.seen_geoms:
        ctx.add("W004", "warning",
                f"Same geometry as feature #{ctx.seen_geoms[key]}. Check for duplicated plots.", path)
    else:
        ctx.seen_geoms[key] = ctx.feature if ctx.feature is not None else -1

    if gtype in ("Point", "MultiPoint"):
        positions = [coords] if gtype == "Point" else (coords if isinstance(coords, list) else [None])
        for k, pos in enumerate(positions):
            _check_position(ctx, pos, f"{path}.coordinates" + ("" if gtype == "Point" else f"[{k}]"))
            ctx.report.points += 1
        area = props.get("Area") if isinstance(props, dict) else None
        if area is None:
            ctx.add("W003", "warning",
                    "Point has no 'Area' property; TRACES will assume 4 ha. Add it if known.", path)
        elif _is_number(area) and Decimal(str(area)) > POINT_MAX_HA:
            ctx.add("E012", "error",
                    f"Point declares Area {area} ha (> 4 ha). Plots over 4 ha need a polygon "
                    "(except cattle establishments).", path)
        return

    polys = [coords] if gtype == "Polygon" else (coords if isinstance(coords, list) else [])
    total = 0.0
    for k, poly in enumerate(polys):
        total += _check_polygon(ctx, poly, f"{path}.coordinates" + ("" if gtype == "Polygon" else f"[{k}]"))
    ctx.report.total_area_ha += total
    ctx.add("I001", "info", f"{gtype} area ≈ {total:.4f} ha.", path)


def validate_data(data: Any, source: str = "<data>") -> Report:
    """Validate an already-parsed GeoJSON object (numbers should be Decimal for precision checks)."""
    report = Report(source=source)
    ctx = _Ctx(report)
    if not isinstance(data, dict) or data.get("type") != "FeatureCollection":
        ctx.add("E002", "error", "Top level must be a GeoJSON FeatureCollection.")
        return report
    features = data.get("features")
    if not isinstance(features, list) or not features:
        ctx.add("E013", "error", "FeatureCollection contains no features.")
        return report
    for i, feat in enumerate(features):
        ctx.feature = i
        report.features += 1
        path = f"features[{i}]"
        if not isinstance(feat, dict) or feat.get("type") != "Feature":
            ctx.add("E003", "error", "Item is not a GeoJSON Feature.", path)
            continue
        props = feat.get("properties") or {}
        if isinstance(props, dict):
            _check_properties(ctx, props, f"{path}.properties")
        _check_geometry(ctx, feat.get("geometry"), props, f"{path}.geometry")
    return report


def parse_text(text: str) -> Any:
    """Parse JSON keeping numbers as Decimal so decimal digits can be counted."""
    return json.loads(text, parse_float=Decimal, parse_int=int)


def validate_text(text: str, source: str = "<text>") -> Report:
    try:
        data = parse_text(text)
    except json.JSONDecodeError as exc:
        report = Report(source=source)
        report.issues.append(Issue("E001", "error", f"Invalid JSON: {exc.msg} (line {exc.lineno}, col {exc.colno})."))
        return report
    except (ValueError, RecursionError) as exc:
        # A number with thousands of digits, or lists nested thousands of levels deep.
        reason = "is nested too deeply" if isinstance(exc, RecursionError) else "contains a number that is too long"
        report = Report(source=source)
        report.issues.append(Issue("E001", "error", f"Invalid JSON: the file {reason}."))
        return report
    report = validate_data(data, source)
    size = len(text.encode("utf-8"))
    if size > SIZE_LIMIT_BYTES:
        report.issues.append(Issue("W005", "warning",
                                   f"File is {size / 1048576:.1f} MB; DDS uploads are reported to be capped at 25 MB. Split it."))
    return report


def validate_file(path: str) -> Report:
    with open(path, "r", encoding="utf-8-sig") as fh:
        return validate_text(fh.read(), source=path)


# ---------------------------------------------------------------- fixer

def _fix_ring(ring: list) -> list:
    out = []
    for pos in ring:
        if not out or [round(float(c), 6) for c in pos[:2]] != [round(float(c), 6) for c in out[-1][:2]]:
            out.append(pos)
    if out and out[0][:2] != out[-1][:2]:
        out.append(list(out[0]))
    return out


def fix_data(data: Any) -> tuple[Any, list[str]]:
    """Apply only safe, lossless repairs.

    Closes open rings, drops consecutive duplicates, corrects the letter case of TRACES
    property names and turns a quoted plain number in Area into a number.

    It never invents coordinates or precision. Returns (fixed_data, changes).
    """
    changes: list[str] = []
    if not isinstance(data, dict):
        return data, changes
    for i, feat in enumerate(data.get("features") or []):
        props = (feat or {}).get("properties")
        if isinstance(props, dict):
            renames = _misspelled_properties(props)
            if renames:
                feat["properties"] = props = {renames.get(k, k): v for k, v in props.items()}
                changes += [f"features[{i}]: property {a} renamed to {b}" for a, b in renames.items()]
            area = props.get("Area")
            if isinstance(area, str) and _PLAIN_NUMBER.fullmatch(area.strip()):
                props["Area"] = Decimal(area.strip())
                changes.append(f'features[{i}]: Area "{area}" turned into a number')
        geom = (feat or {}).get("geometry") or {}
        gtype, coords = geom.get("type"), geom.get("coordinates")
        polys = [coords] if gtype == "Polygon" else coords if gtype == "MultiPolygon" else []
        for poly in polys or []:
            for r, ring in enumerate(poly or []):
                if isinstance(ring, list) and ring and all(isinstance(p, list) for p in ring):
                    fixed = _fix_ring(ring)
                    if fixed != ring:
                        poly[r] = fixed
                        changes.append(f"features[{i}]: ring {r} closed/deduplicated "
                                       f"({len(ring)} -> {len(fixed)} positions)")
    return data, changes


def dumps(data: Any, indent: int = 2) -> str:
    """Serialize keeping Decimal digits exactly as they were written."""
    def enc(o: Any, level: int) -> str:
        pad, pad_in = " " * (indent * level), " " * (indent * (level + 1))
        if isinstance(o, Decimal):
            return str(o)
        if isinstance(o, dict):
            if not o:
                return "{}"
            items = [f"{pad_in}{json.dumps(k, ensure_ascii=False)}: {enc(v, level + 1)}" for k, v in o.items()]
            return "{\n" + ",\n".join(items) + "\n" + pad + "}"
        if isinstance(o, list):
            if all(isinstance(x, (int, Decimal, float)) and not isinstance(x, bool) for x in o):
                return "[" + ", ".join(enc(x, level) for x in o) + "]"
            if not o:
                return "[]"
            return "[\n" + ",\n".join(pad_in + enc(x, level + 1) for x in o) + "\n" + pad + "]"
        return json.dumps(o, ensure_ascii=False)
    return enc(data, 0) + "\n"


def iter_reports(paths: Iterable[str]) -> Iterable[Report]:
    for p in paths:
        try:
            yield validate_file(p)
        except (OSError, UnicodeDecodeError) as exc:
            r = Report(source=p)
            r.issues.append(Issue("E001", "error", f"Cannot read file: {exc}"))
            yield r
