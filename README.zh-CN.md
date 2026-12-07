# Raster to Print (`raster-to-print`)

[![GitHub license](https://img.shields.io/badge/license-MIT-blue.svg)](https://github.com/sylphlin/raster-to-print/blob/main/LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-brightgreen.svg)](https://www.python.org/)
[![VTracer](https://img.shields.io/badge/VTracer-Spline%20Tracing-orange.svg)](https://github.com/visioncortex/vtracer)
[![FontTools + HarfBuzz](https://img.shields.io/badge/FontTools-Text%20Outlining-purple.svg)](https://github.com/fonttools/fonttools)
[![PDF/X-1a](https://img.shields.io/badge/PDF%2FX--1a-DeviceCMYK-red.svg)](https://www.ghostscript.com/)
[![Platform](https://img.shields.io/badge/platform-Linux%20%7C%20macOS-lightgrey.svg)]()

[English (en)](README.md) | [繁體中文 (zh-TW)](README.zh-TW.md) | [简体中文 (zh-CN)](README.zh-CN.md) | [日本語 (ja)](README.ja.md) | [한국어 (ko)](README.ko.md)

---

## 概述

**Raster to Print (`raster-to-print`)** 是一个专为商业印刷设计的 Antigravity Agent Skill，可将高分辨率位图海报、宣传单与信息图（`PNG` / `JPG`）转换为**印刷级纯矢量文件**。流程整合了 **VTracer** 堆叠样条曲线描图（防止 Logo 色块接缝露白）、锐利方块 QR Code 保留、跨平台 **FontTools + HarfBuzz** 文字全转曲（零 `<text>` 残留）、可调式**满版出血与四角裁切线**，以及 **Ghostscript + pikepdf** CMYK PDF/X-1a 转档与印前自动体检。

每次运行可同时产出“**可进 Illustrator 微调的全转曲 SVG**”与“**可直接交由印刷厂生产的 CMYK PDF/X-1a**”，并在 **Linux** 与 **macOS** 上一致运行。

---

## 核心架构与处理流程

```mermaid
flowchart TD
    classDef inputStyle fill:#2D3748,stroke:#4A5568,stroke-width:2px,color:#fff;
    classDef stage1Style fill:#2B6CB0,stroke:#2C5282,stroke-width:2px,color:#fff;
    classDef stage2Style fill:#319795,stroke:#285E61,stroke-width:2px,color:#fff;
    classDef stage3Style fill:#4C51BF,stroke:#3C366B,stroke-width:2px,color:#fff;
    classDef stage4Style fill:#6B46C1,stroke:#553C9A,stroke-width:2px,color:#fff;
    classDef outputStyle fill:#276749,stroke:#1C4532,stroke-width:2px,color:#fff;

    subgraph Inputs["输入源图"]
        IN["高分辨率海报 / 宣传单原图<br/>(PNG / JPG)"]:::inputStyle
    end

    subgraph S1["阶段 1：分辨率把关与 QR 解码 (inspect_image.py)"]
        INS["像素尺寸检查与分段裁切<br/>(确认小字清晰度 + OpenCV QR 解码)"]:::stage1Style
    end

    subgraph S2["阶段 2：品牌 Logo 与 QR 矢量描绘 (trace_region.py)"]
        LOGO["公司 Logo 与多色图标<br/>(VTracer 堆叠样条拟合 — 零白缝)"]:::stage2Style
        QR["QR Code 黑白方块<br/>(90 度锐利直角多边形)"]:::stage2Style
    end

    subgraph S3["阶段 3：分层矢量重绘与文字转曲 (outline_svg_text.py)"]
        LAY["图层化矢量重建<br/>(300 DPI 物理 mm 尺寸 + 渐变 + 卡片)"]:::stage3Style
        OUTL["跨平台文字全转曲<br/>(FontTools + HarfBuzz — 无字体依赖)"]:::stage3Style
        LAY --> OUTL
    end

    subgraph S4["阶段 4：满版出血与 CMYK PDF/X-1a (prepare_bleed_svg.py / export_cmyk_pdf.py)"]
        BLEED["满版出血延伸与裁切标记<br/>(默认 3 mm 出血 + 四角裁切线)"]:::stage4Style
        CMYK["Ghostscript PDF/X-1a + pikepdf 自动体检<br/>(DeviceCMYK + TrimBox/BleedBox + 零 RGB 检查)"]:::stage4Style
        BLEED --> CMYK
    end

    subgraph Deliverables["最终印刷交付产物"]
        OUT_SVG["可编辑印刷用 SVG<br/>(<name>_print_bleed.svg)"]:::outputStyle
        OUT_PDF["可直接送印 CMYK PDF/X-1a<br/>(<name>_print_cmyk.pdf)"]:::outputStyle
    end

    IN --> INS
    INS --> LOGO
    INS --> QR
    LOGO --> LAY
    QR --> LAY
    OUTL --> BLEED
    BLEED --> OUT_SVG
    CMYK --> OUT_PDF
```

1. **高分辨率把关与 QR 解码**：若聊天平台上传的图片被自动压缩，Agent 会立即停止并请求本机高分辨率原图路径，避免小字与 QR Code 失真。
2. **Logo 零字体模拟规范**：严禁使用系统字体替代任何公司 Logo 或合作伙伴字标，统一通过 `vtracer` 从原图描绘为无白缝的堆叠矢量路径。
3. **跨平台文字全转曲**：自动将所有 `<text>` 与 `<tspan>` 转为贝塞尔曲线 `<path>`，在任何系统或印刷 RIP 中打开均不会缺字跑版。
4. **满版出血与裁切线**：默认向外延伸 **3 mm** 出血并绘制四角裁切线（均可通过对话参数调整或关闭）。
5. **CMYK PDF/X-1a 与自动体检**：转为 PDF 1.3 `DeviceCMYK`（无 Chrome 时自动使用 `cairosvg` 备援），将四色黑规范化为纯黑 `100% K`，写入 `TrimBox` / `BleedBox`，并以 `pikepdf` 检查 `OutputIntents`、零字体、零 RGB 与零未扁平化 `/SMask`（无需 Java）。
6. **免浏览器预览渲染（`render_preview.py`）**：通过 `resvg-py` 跨平台将 SVG 渲染为 PNG 进行视觉与 QR 扫描验证。

---

## 安装方式

```bash
agy plugin install https://github.com/sylphlin/raster-to-print
```

- **[uv](https://docs.astral.sh/uv/)**：运行时自动按需加载 Python 依赖（`vtracer` 提供预编译包，**无需安装 Rust**）。
- **Google Chrome / Chromium** *(可选；无浏览器时 PDF 自动使用 `cairosvg` 备援，PNG 预览直接使用 `resvg-py`)*。
- **Ghostscript + ICC Profiles** *(可选，仅导出 CMYK PDF/X-1a 时需要)*：
  - **Linux (Debian/Ubuntu)**：`sudo apt-get install -y ghostscript icc-profiles`
  - **macOS**：`brew install ghostscript`

---

## Antigravity 使用方式与 Prompt 示例

> [!IMPORTANT]
> **请务必使用 `@文件`（例如 `@poster_highres.png`）或粘贴本地文件路径来指定图片。** 切勿直接将图片拖拽或粘贴到聊天窗口中，因为聊天平台会自动将大图压缩成低分辨率小图，导致小字与 QR Code 模糊无法识别。

在 Antigravity 中直接通过自然语言对话或 `/raster-to-print` 即可触发完整流程（**文字全转曲、Logo/QR 原图描绘、3 mm 出血、四角裁切线与亚洲 CMYK PDF/X-1a 均为默认开启**）：

### 默认规格总览

直接运行 `/raster-to-print @poster_highres.png` 时，会自动应用以下默认配置：

| 项目 | 默认值 | 可支持选项 |
| :--- | :--- | :--- |
| **输出格式** | `SVG + PDF`（全转曲含出血 SVG + CMYK PDF/X-1a） | `SVG + PDF`、`SVG`、`PDF` |
| **文字转曲** | 开启（剩余 `<text>` 标签数：`0`） | 默认强制启用 |
| **Logo / QR 描绘** | Logo 采用 `vtracer` 无白缝曲线；QR 采用 90° 锐利方块 | 默认启用（特殊图标可加 `--force-trace`） |
| **写实照片防护** | 整张写实图直接阻挡；局部小照片禁止转矢量，询问是否裁剪高分辨率位图嵌入 | 自动检测 + 混合版面交互确认 |
| **满版出血** | 四周各 **`3 mm`** | 任意 mm 数值（如 `0mm`、`3mm`、`5mm`、`10mm`） |
| **四角裁切线** | 开启（独立图层 `layer-crop-marks`，位于出血区外侧） | `开启 (on)`、`关闭 (off)` |
| **区域 / ICC 标准** | `auto`（语系优先：亚洲 `JapanColor`、欧洲 `FOGRA39`、北美 `GRACoL`） | `auto`、`asia`、`eu`、`na` 或自定义 `.icc` 路径 |
| **PDF 页面框** | 自动写入 `TrimBox` 与 `BleedBox` | 默认强制写入 |
| **印前体检（Preflight）** | 开启（PDF 1.3、`OutputIntents`、0 字体、0 RGB、0 `/SMask`、`100% K`、TAC 与极细线检查） | 默认强制检查 |

### 场景 1：一行快速出图（全部默认）

```text
/raster-to-print @poster_highres.png
```

### 场景 2：明确指定输出参数

```text
/raster-to-print 原图: @poster_highres.png, 出血: 3mm, 输出: SVG + PDF
```

### 场景 3：仅导出全转曲 SVG（供 Illustrator 微调）

```text
/raster-to-print 原图: @poster_highres.png, 输出: SVG
```

### 场景 4：大型展架 / 易拉宝（自定义出血、关闭裁切线）

```text
/raster-to-print 原图: @rollup_banner.png, 出血: 10mm, 裁切线: 关闭
```

### 场景 5：欧洲印刷标准（使用 `Coated FOGRA39`）

```text
/raster-to-print 原图: @poster_highres.png, ICC: CoatedFOGRA39
```

---

## 授权协议

本项目采用 [MIT License](LICENSE) 开源协议。
