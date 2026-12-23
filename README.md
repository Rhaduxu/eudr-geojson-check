# eudr-geojson-check

Catch EUDR geolocation errors **before** TRACES rejects your Due Diligence Statement.

`eudr-check` validates the GeoJSON plot files that operators, traders, exporters and cooperatives attach to EUDR Due Diligence Statements. It is pure Python, has zero dependencies and runs offline, so supplier data never leaves your machine.

```
$ eudr-check examples/invalid.geojson --quiet
FAIL examples/invalid.geojson: 6 feature(s), 3 point(s), 2 polygon(s), 7 error(s), 2 warning(s)
  W001 features[0].geometry.coordinates: [6.812477, -95.521834] looks like [latitude, longitude]...
  E007 features[1].geometry.coordinates: longitude -5.52 has 2 decimal digits; EUDR requires at least 6.
  E012 features[2].geometry: Point declares Area 12.5 ha (> 4 ha). Plots over 4 ha need a polygon...
  E008 features[3].geometry.coordinates[0]: Ring is not closed...
  E011 features[4].geometry.coordinates[0]: Ring self-intersects...
  E004 features[5].geometry: Geometry type 'LineString' is not accepted...
```

## Install

```bash
pip install eudr-geojson-check          # once published on PyPI
# or from source
pip install git+https://github.com/Rhaduxu/eudr-geojson-check
```

## Use

```bash
eudr-check plots.geojson                 # human-readable report, exit code 1 on errors
eudr-check *.geojson --format json       # machine-readable, for pipelines and n8n
eudr-check plots.geojson --strict        # warnings also fail
eudr-check plots.geojson --fix fixed.geojson   # safe repairs, then re-validate
```

As a library:

```python
from eudr_geojson_check import validate_file

report = validate_file("plots.geojson")
print(report.ok, report.total_area_ha)
for issue in report.errors:
    print(issue.code, issue.path, issue.message)
```

In CI (GitHub Actions):

```yaml
- run: pip install eudr-geojson-check
- run: eudr-check data/*.geojson --strict
```

## What it checks

| Code | Level | Rule |
|---|---|---|
| E001 | error | File is not valid JSON |
| E002 | error | Top level is not a `FeatureCollection` |
| E003 | error | Item is not a valid `Feature` / has no geometry |
| E004 | error | Geometry type other than Point, MultiPoint, Polygon, MultiPolygon |
| E005 | error | Coordinate is not a `[longitude, latitude]` number pair |
| E006 | error | Coordinate outside WGS84 range |
| E007 | error | Fewer than 6 decimal digits (trailing zeros are counted correctly) |
| E008 | error | Polygon ring not closed |
| E009 | error | Ring with fewer than 4 positions |
| E010 | error | Ring with zero area |
| E011 | error | Ring self-intersects |
| E012 | error | Point declares `Area` above 4 ha (a polygon is required, except cattle) |
| E013 | error | Empty FeatureCollection |
| E014 | error | Polygon has a hole (inner ring), which TRACES does not support |
| E015 | error | `Area` is not a number (TRACES reads `"3"` as 0) |
| E016 | error | `ProducerCountry` is not an ISO 3166-1 two-letter code |
| W001 | warning | Latitude and longitude look swapped |
| W002 | warning | Consecutive duplicate positions after rounding to 6 decimals |
| W003 | warning | Point without `Area` (TRACES assumes 4 ha) |
| W004 | warning | Same geometry appears twice in the file |
| W005 | warning | File above the reported 25 MB DDS limit |
| W006 | warning | Very large ring, self-intersection check skipped |
| W007 | warning | Property name in the wrong letter case, such as `productionplace` (TRACES ignores it) |
| I001 | info | Approximate polygon area in hectares |

`--fix` only makes lossless repairs: it closes open rings, removes consecutive duplicate positions, corrects the letter case of TRACES property names and turns a quoted `Area` such as `"3"` into a number. It does not remove holes, because that would change the plot. It never invents coordinates or precision.

## What it does not do

It does not check deforestation after 31 December 2020, legality, or whether the plot really produced the commodity. It does not submit anything to TRACES. It checks that the file is well-formed so the submission is not rejected for format reasons. Always confirm against the latest official TRACES GeoJSON specification.

## Sources

- [EUDR GeoJSON File Description](https://eudr.webcloud.ec.europa.eu/tracesnt/help/eudr-documentation/operator/geojson-description.html), TRACES NT help (European Commission)
- Regulation (EU) 2023/1115, Article 2(28) and Article 9 (geolocation, 6 decimal digits, polygons above 4 ha)
- Regulation (EU) 2025/2650 (application from 30 December 2026; 30 June 2027 for micro and small operators)

## Contributing

Issues and pull requests are welcome, especially real-world error cases (anonymised) from exporters and cooperatives. Run the tests with:

```bash
python -m unittest discover -s tests
```

## License

MIT
