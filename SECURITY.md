# Security Policy

## Scope Notice

PolyBudget performs bounded static header and glTF metadata inspection offline.

- Input `.glb` and `.gltf` files are strictly bounded and validated for duplicate JSON keys, BOMs, out-of-bounds `bufferView`/`accessor` indices, node cycles, symlink/reparse points, and `../` path traversal.
- `server.py` exposes static read-only audits only (`read_only_hint=True`, `open_world_hint=False`), never writes output files, and never invokes a GPU or network client.
- Static HTML reports (`report.html`) include a strict zero-script Content Security Policy and escape all asset/texture strings.

## Reporting a Vulnerability

Please use GitHub's private vulnerability reporting channel if enabled for the repository. If no private channel is available, open an issue requesting private maintainer contact without posting exploit payloads or proprietary assets.

安全漏洞请优先通过仓库私密安全报告通道反馈；若无私密入口，请在公开 issue 中仅请求私下联系，切勿公开披露利用载荷或私有资产。
