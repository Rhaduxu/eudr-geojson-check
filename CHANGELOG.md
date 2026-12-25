# Changelog

## 0.2.1

- A malformed file (very deep nesting, a number with thousands of digits, or text that is not UTF-8) is reported as E001. Before, it stopped the program, and the other files were not checked.

## 0.2.0

- New error E014: polygons with holes. Version 0.1.0 accepted them, but TRACES does not support holes.
- New error E015: `Area` that is not a number. TRACES reads `"3"` as 0.
- New error E016: `ProducerCountry` that is not an ISO 3166-1 two-letter code.
- New warning W007: TRACES property names in the wrong letter case.
- `--fix` now corrects property name case and quoted `Area` values.
- Tests run on every push and pull request.

## 0.1.0

- First version.
