# PolyBudget

[English](README.md) · [简体中文](README.zh-CN.md)

[![CI](https://github.com/LeeJUNhao791/polybudget/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/LeeJUNhao791/polybudget/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/LeeJUNhao791/polybudget)](https://github.com/LeeJUNhao791/polybudget/releases/latest)
[![MIT License](https://img.shields.io/badge/license-MIT-green)](LICENSE)

**CI 流水线里的 `.glb` 3D 资产 Lighthouse**：**零 GPU、零第三方依赖**，静态拦截 Draw Call 爆炸、300 MB+ 解码纹理显存炸弹，以及缺失 KTX2 / Draco 压缩的问题资产。

> 稳定版 [**v0.1.0**](https://github.com/LeeJUNhao791/polybudget/releases/tag/v0.1.0)：零打包 Python 3.11+ 纯标准库布局（`python -B -m polybudget --version` 输出 `polybudget 0.1.0`）。

![PolyBudget 15 秒终端实机演示（clean-chair.glb 与 vram-bomb-chair.glb 审计对比）](docs/assets/polybudget-demo.gif)

![PolyBudget 离线 PASS 与 FAIL 对比示意图（clean-chair.glb 与 vram-bomb-chair.glb）](docs/assets/polybudget-demo.svg)

*合成示例：`examples/clean-chair.glb` 启用 KTX2 BasisU 与 Draco 压缩，获得 **100/100（A 级，退出码 `0`）**；而 `examples/vram-bomb-chair.glb` 磁盘体积仅 **0.11 MiB**，却在 GPU 中解码膨胀为 **341.33 MiB 显存**并产生 **48 次 Draw Call**，被判定为 **40/100（F 级，退出码 `1`）**并给出量化瘦身处方。*

## 15 秒快速体验

核心 CLI 与测试套件仅依赖 **Python 3.11+ 标准库**，无需显卡驱动或第三方依赖，直接在仓库根目录运行：

```sh
# 1. 生成合成示例 .glb 资产（若仓库中尚未包含二进制夹具）
python -B examples/generate_examples.py

# 2. 按 mobile-web 预设体检合规资产（PASS -> A 级，退出码 0）
python -B -m polybudget check examples/clean-chair.glb --format markdown

# 3. 拦截 Draw Call 爆炸与 341 MiB 显存炸弹（FAIL -> F 级，退出码 1）
python -B -m polybudget check examples/vram-bomb-chair.glb --format markdown

# 4. 导出确定性 JSON + Markdown + 零脚本静态 HTML + SVG 评分卡
python -B -m polybudget check examples/clean-chair.glb --out demo-report

# 5. 运行标准库单元测试套件
python -B -m unittest discover -s tests -v
```

`--out <new_dir>` 仅向**不存在的新目录**写入四份确定性产物：`report.json`、`report.md`、零脚本 CSP 加固 `report.html` 与 `budget-card.svg`。若目标路径已存在（哪怕是**空目录**），工具直接拒绝覆盖并返回 `E_OUTPUT_EXISTS`（退出码 `2`）。

## 内置设备预算预设

| 预设 | 最大三角形 | 最大 Draw Call | 最大解码显存 | 单图最大边长 | 最大磁盘体积 | 网格压缩阈值 | KTX2 压缩阈值 |
|---|---|---|---|---|---|---|---|
| `mobile-web` *（默认）* | `100,000` | `25` | `48.0 MiB` | `2048 px` | `15.0 MiB` | `> 10,000 tris` | `> 512 px` |
| `android-xr` | `75,000` | `15` | `32.0 MiB` | `2048 px` | `12.0 MiB` | `> 5,000 tris` | `> 512 px` |
| `ecommerce-viewer` | `250,000` | `40` | `96.0 MiB` | `2048 px` | `25.0 MiB` | `> 25,000 tris` | `> 1024 px` |
| `strict-60fps` | `30,000` | `8` | `16.0 MiB` | `1024 px` | `5.0 MiB` | `> 2,000 tris` | `> 256 px` |

传入 `--budget <custom.json>` 可按需覆盖任意预算字段（`max_triangles`、`max_draw_calls`、`max_texture_vram_mib`、`max_texture_dimension`、`max_file_size_mib`、`max_skin_joints`、`max_morph_targets`、`mesh_compression_threshold_tris`、`require_ktx2_above_px`、`strict_compression`）。

## 核心架构（零 GPU 静态解析）

| 模块 | 职责说明 |
|---|---|
| `polybudget/glb_parser.py` | 安全解析 `.glb`（魔数 `0x46546C67`、版本 2、对齐 JSON/BIN 块、256 MiB 上限）与 `.gltf`（严格限制本地相对路径，拦截 `../` 逃逸、绝对路径、符号链接/联接点与外部 URL 协议），拒绝重复 JSON 键、BOM、节点环路及越界 `bufferView`/`accessor`。 |
| `polybudget/texture_probe.py` | 仅读取头部字节即可探测 **PNG**（`IHDR`）、**JPEG**（`SOF0`..`SOF15`）、**WebP**（`VP8X`/`VP8`/`VP8L`）与 **KTX2**（`vkFormat`/`supercompressionScheme`/`levelCount`）分辨率与编码格式；对比磁盘大小与解码后 GPU `RGBA8888` + `1.33x` Mipmap 显存，精准抓出“磁盘极小、显存爆炸”的 `TEXTURE_VRAM_BOMB`。 |
| `polybudget/budget.py` | 评估几何面数、Draw Call、解码显存、纹理尺寸、磁盘体积、骨骼关节数、变形目标数及 `Draco`/`Meshopt`/`KTX2` 压缩状态；计算 Lighthouse 风格 `0..100` 评分与 `A`..`F` 等级，并输出量化优化处方。 |
| `polybudget/report.py` & `polybudget/svg_card.py` | 输出确定性 `report.json`、`report.md`、零脚本 CSP 加固 `report.html`（严格 XSS 转义）与 `budget-card.svg`（含 VRAM/Draw Call/Triangles 进度条与等级环），零宿主机绝对路径泄露。 |

## CLI 参数与退出码

```text
python -B -m polybudget check <asset.glb|asset.gltf>
  [--preset mobile-web|android-xr|ecommerce-viewer|strict-60fps]
  [--budget FILE]
  [--fail-on-warning]
  [--format json|markdown]
  [--out NEW_DIR]
  [--svg NEW_SVG_PATH]
```

| 退出码 | 含义 |
|---|---|
| `0` | 资产满足所有错误级预算检查（默认允许 warning 告警，传入 `--fail-on-warning` 时告警亦判定失败）。 |
| `1` | 存在超标或失败门禁（若指定合法 `--out` 或 `--svg`，仍会写出完整报告与 `FAIL` 评分卡）。 |
| `2` | 参数错误（`E_ARGUMENT`）、不安全路径/符号链接/越界（`E_UNSAFE_PATH`）、损坏的 GLB/glTF（`E_INPUT_INVALID` / `E_JSON` / `E_SCHEMA`）、I/O 错误（`E_READ_ERROR` / `E_IO`）或目标已存在（`E_OUTPUT_EXISTS`）。 |

## GitHub Action (`action.yml`) 与便携式 Skill (`skills/polybudget`)

可在仓库 PR 工作流中直接引用复合 Action 拦截超标 3D 资产：

```yaml
- uses: actions/checkout@v4
- uses: LeeJUNhao791/polybudget@v0.1.0
  with:
    target_asset: examples/clean-chair.glb
    preset: mobile-web
    out_dir: polybudget-report
```

项目同时自带独立便携式 Agent Skill [skills/polybudget/SKILL.md](skills/polybudget/SKILL.md)。

## 可选只读 MCP 适配器 (`server.py`)

针对 MCP 客户端，项目提供解耦的只读适配层 [server.py](server.py)（依赖锁定于 [requirements-mcp.txt](requirements-mcp.txt)），仅暴露唯一工具：

- `polybudget_audit(asset_path: str, preset: str = "mobile-web")` —— 标注 `read_only_hint=True` 与 `open_world_hint=False`。
- 绝不修改资产、绝不写磁盘文件、绝不调用 GPU、绝不发起网络请求。

```sh
pip install -r requirements-mcp.txt
python server.py
```

## 诚实边界与已知限制

- **纯静态头部与元数据检查**：PolyBudget 仅解析二进制 GLB 块、glTF JSON 与图片文件头，不启动 GPU、光栅化管线或着色器编译器。
- **显存估算模型**：PNG/JPEG/WebP 按标准 GPU `RGBA8888` 上传并乘以 `1.333x`（`4/3`）Mipmap 链估算；KTX2 BasisU 按 `0.5 B/px`（BasisLZ/ETC1S）或 `1.0 B/px`（UASTC/BC7/ASTC4x4）估算。实际运行期显存仍受引擎关闭 Mipmap 或降级解压影响。
- **压缩网格面数统计**：针对 `KHR_draco_mesh_compression` / `EXT_meshopt_compression` 图元，三角形与顶点数取自 glTF `accessor.count` 声明，不执行几何解压。
- **不泄露宿主机绝对路径**：所有报告仅记录资产文件名、包内相对 POSIX 纹理路径及确定性 `asset_sha256` 指纹。

## 贡献、安全与开源协议

请参阅 [CHANGELOG.md](CHANGELOG.md)、[CONTRIBUTING.md](CONTRIBUTING.md)、[SECURITY.md](SECURITY.md) 与 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)。采用 [MIT License](LICENSE) 开源。
