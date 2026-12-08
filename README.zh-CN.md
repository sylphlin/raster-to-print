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

    subgraph S1["阶段 1：分辨率把关、QR 解码与 2D 切片 (inspect_image.py)"]
        INS["尺寸检查、OpenCV QR 解码与自适应 2D 切片<br/>(沿留白缝隙切出 1536 px 高清图块，支持竖/横/大方图)"]:::stage1Style
    end

    subgraph S2["阶段 2：品牌 Logo 与 QR 矢量描绘 (trace_region.py)"]
        LOGO["公司 Logo 与多色图标<br/>(VTracer 堆叠样条拟合 — 零白缝)"]:::stage2Style
        QR["QR Code 黑白方块<br/>(90 度锐利直角多边形)"]:::stage2Style
    end

    subgraph S3["阶段 3：分层重建与一站式定稿验证 (finalize_svg.py)"]
        LAY["图层化矢量重建<br/>(300 DPI 物理 mm 尺寸 + 渐变 + 卡片)"]:::stage3Style
        FIN["一次完成：转曲 + 3mm 出血裁切线 + 预览与 QR 把关<br/>(FontTools 零文字 + resvg-py 渲染验证)"]:::stage3Style
        LAY --> FIN
    end

    subgraph S4["阶段 4：CMYK PDF/X-1a 转档与体检 (export_cmyk_pdf.py)"]
        CMYK["Ghostscript PDF/X-1a + pikepdf 自动体检<br/>(DeviceCMYK + 100% K + TrimBox/BleedBox + 零 RGB)"]:::stage4Style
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
    FIN --> OUT_SVG
    FIN --> CMYK
    CMYK --> OUT_PDF
```

1. **高分辨率把关、QR 解码与自适应 2D 切片（`inspect_image.py`）**：确认像素尺寸并以 OpenCV 解码 QR Code；依 Gemini 4 单张 `1,120 tokens` 预算自动将竖式长图（`1×N`）、横向背板（`M×1`）或超大正方形图（`N×N`）沿留白缝隙切块（含 8% 重叠缓冲，每块对齐 `1536 px`）。若图片遭压缩或属写实照片，Agent 会立即停止并提醒用户。
2. **Logo 零字体模拟规范（`trace_region.py`）**：严禁使用系统字体替代任何公司 Logo 或合作伙伴字标，统一通过 `vtracer` 描绘为无白缝的堆叠矢量路径；QR Code 采用 90° 锐利方块。
3. **一站式碰撞检查、转曲、出血与自适应 2D 切片把关（`finalize_svg.py` + `outline_svg_text.py`）**：单次命令自动检查描图群组与文字是否误重叠（回报精确像素以便缩小裁切重描）、完成文字全转曲（无中文字体时自动缓存开源 Noto Sans CJK）、延伸 `3 mm` 满版出血与四角裁切线，并以 `resvg-py` 输出沿留白缝隙切分的 2D 高清预览切片与验证 QR Code，通过后再转 PDF。
4. **CMYK PDF/X-1a 与自动体检（`export_cmyk_pdf.py`）**：转为 PDF 1.3 `DeviceCMYK`（语系优先自动选区域 ICC，无 Chrome 时自动使用 `cairosvg` 备援），将四色黑规范化为纯黑 `100% K`，写入 `TrimBox` / `BleedBox`，并以 `pikepdf` 验证 `OutputIntents`、零字体、零 RGB、零 `/SMask`、TAC 与极细线。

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

在 Antigravity 中直接输入 `/raster-to-print` 即可触发完整印前流程；文字全转曲、`vtracer` Logo/QR 描绘、`3 mm` 满版出血、四角裁切线与语系优先区域 CMYK PDF/X-1a（`--region auto`）均默认自动套用：

### 默认规格总览

运行 `/raster-to-print @poster_highres.png` 会自动完成文字全转曲、Logo/QR 精准描绘、写实照片防护，以及写入 `TrimBox`/`BleedBox` 与 PDF 1.3 印前体检；以下为可自由调整的参数选项：

| 项目 | 默认值 | 可支持选项 |
| :--- | :--- | :--- |
| **输出格式** | `SVG + PDF`（全转曲含出血 SVG + CMYK PDF/X-1a） | `SVG + PDF`、`SVG`、`PDF` |
| **满版出血** | 四周各 **`3 mm`** | 任意 mm 数值（如 `0mm`、`3mm`、`5mm`、`10mm`） |
| **四角裁切线** | `开启 (on)`（独立图层 `layer-crop-marks`，位于出血区外侧） | `开启 (on)`、`关闭 (off)` |
| **区域 / ICC 标准** | `auto`（语系优先：亚洲 `JapanColor`、欧洲 `FOGRA39`、北美 `GRACoL`） | `auto`、`asia`、`eu`、`na` 或自定义 `.icc` 路径 |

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
