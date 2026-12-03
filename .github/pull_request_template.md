## Summary

## Verification

- `python -B -m unittest discover -s tests -v`:
- `python -B examples/generate_examples.py`:
- Platforms tested:
- Skips or limitations:

## Checklist

- [ ] Core CLI and `tests/` use Python 3.11+ standard library only (zero third-party deps, zero GPU).
- [ ] `--out` and `--svg` non-overwriting behavior (`E_OUTPUT_EXISTS`) and deterministic reports preserved.
- [ ] `README.md`, `README.zh-CN.md`, and `skills/polybudget/references/presets.md` updated if rules or presets changed.
- [ ] No proprietary assets, local host paths, or `<script>` tags in HTML output.
