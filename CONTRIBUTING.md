# Contributing to PolyBudget

Use Python 3.11 or newer. Core CLI and test dependencies must remain **Python standard library only** (`requirements-mcp.txt` is reserved strictly for the optional `server.py` MCP adapter).

1. Reproduce parser, VRAM probe, or budget rule issues using a minimal synthetic `.glb`/`.gltf` fixture (generated via pure Python in `tests/` or `examples/generate_examples.py`).
2. Add a regression test under `tests/` and verify it fails before your fix.
3. Keep VRAM estimation formulas, preset thresholds, and error codes explicit; update `skills/polybudget/references/presets.md`, `README.md`, and `README.zh-CN.md` when rules or presets change.
4. Run the full suite and checks before opening a PR:
   - `python -B -m unittest discover -s tests -v`
   - `python -B examples/generate_examples.py`
   - `python -B -m polybudget check examples/clean-chair.glb --format markdown`
5. Never submit proprietary 3D models, private textures, real credentials, or local workstation paths.

欢迎提交中文 issue 和 PR。请附最小公开合成样例与完整测试输出，严禁上传私有 3D 模型、真实凭据或本机隐私路径。
