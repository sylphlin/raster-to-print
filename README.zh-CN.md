# Raster to Print (`raster-to-print`)

[![GitHub license](https://img.shields.io/badge/license-MIT-blue.svg)](https://github.com/sylphlin/raster-to-print/blob/main/LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-brightgreen.svg)](https://www.python.org/)
[![VTracer](https://img.shields.io/badge/VTracer-Spline%20Tracing-orange.svg)](https://github.com/visioncortex/vtracer)
[![FontTools + HarfBuzz](https://img.shields.io/badge/FontTools-Text%20Outlining-purple.svg)](https://github.com/fonttools/fonttools)
[![PDF/X-1a](https://img.shields.io/badge/PDF%2FX--1a-DeviceCMYK-red.svg)](https://www.ghostscript.com/)
[![Platform](https://img.shields.io/badge/platform-Linux%20%7C%20macOS-lightgrey.svg)]()

[English (en)](README.md) | [繁體中文 (zh-TW)](README.zh-TW.md) | [简体中文 (zh-CN)](README.zh-CN.md) | [日本語 (ja)](README.ja.md) | [한국어 (ko)](README.ko.md)

---

## 为什么需要这个 Skill？

### 我们面临的问题

如今用 AI 几秒就能生成精美海报、宣传单与信息图，但 AI 输出的永远只有平面位图（`PNG` / `JPG`），**没有可编辑的原始矢量设计源文件（`.ai` / `.psd`）**——这正是启发本 Skill 的核心初衷（同样适用于丢失源文件、仅剩成品图的情况）。当你准备把这类图片真正送去商业印刷时，往往会遇到以下痛点：

- **一般自动描图会毁掉细节**：小字糊成一团、公司 Logo 比例走样、QR Code 无法扫描。
- **印刷厂退件或印坏**：打开后缺字体跑版、没留满版出血裁出白边、黑色小字与 QR Code 被转成四色黑套印发虚。

### `raster-to-print` 如何解决？

只需在 Antigravity 中用 `@文件` 指定高分辨率原图，它就能自动产出**两份印刷级文件**（同时支持 **Linux** 与 **macOS**）：

1. **可进 Illustrator 微调的纯矢量 SVG**（`<name>_print_bleed.svg`）：所有文字全转曲不缺字、公司 Logo 与原版 QR Code 精准还原，并自动补好满版出血与四角裁切线。
2. **可直接交给印刷厂的印刷用 CMYK PDF**（`<name>_print_cmyk.pdf`）：自动套用对应地区的商业印刷色彩规范，并完成印前质量检查。

---

## 快速开始

### 1. 安装 Antigravity Plugin

```bash
agy plugin install https://github.com/sylphlin/raster-to-print
```

### 2. 在 Antigravity 中使用

> [!IMPORTANT]
> **请务必使用 `@文件`（例如 `@poster_highres.png`）或本地文件路径来指定图片。** 切勿直接将图片拖拽或粘贴到聊天窗口中，因为聊天平台会自动将大图压缩成低分辨率小图，导致小字与 QR Code 模糊无法识别。

直接输入 `/raster-to-print @poster_highres.png` 即可自动完成文字全转曲、Logo/QR 精准描绘、写实照片防护、3 mm 满版出血与裁切线、视觉与 QR 验证，并导出通过体检的 CMYK PDF。

### 可调整参数与默认规格

| 项目 | 默认值 | 可支持选项 |
| :--- | :--- | :--- |
| **输出格式** | `SVG + PDF` | `SVG + PDF`、`SVG`、`PDF` |
| **满版出血** | 四周各 **`3 mm`** | 任意 mm 数值（如 `0mm`、`3mm`、`5mm`、`10mm`） |
| **四角裁切线** | `开启 (on)`（独立图层 `layer-crop-marks`，位于出血区外侧） | `开启 (on)`、`关闭 (off)` |
| **区域 / ICC 标准** | `auto`（语系优先：亚洲 `JapanColor`、欧洲 `FOGRA39`、北美 `GRACoL`） | `auto`、`asia`、`eu`、`na` 或自定义 `.icc` 路径 |

### 常用场景

- **一行快速出图（全部默认）**：
  ```text
  /raster-to-print @poster_highres.png
  ```
- **明确指定输出参数**：
  ```text
  /raster-to-print 原图: @poster_highres.png, 出血: 3mm, 输出: SVG + PDF
  ```
- **仅导出全转曲 SVG（供 Illustrator 微调）**：
  ```text
  /raster-to-print 原图: @poster_highres.png, 输出: SVG
  ```
- **大型展架 / 易拉宝（自定义出血、关闭裁切线）**：
  ```text
  /raster-to-print 原图: @rollup_banner.png, 出血: 10mm, 裁切线: 关闭
  ```
- **欧洲印刷标准（`Coated FOGRA39`）**：
  ```text
  /raster-to-print 原图: @poster_highres.png, ICC: CoatedFOGRA39
  ```

---

## 技术架构与实战挑战

```mermaid
flowchart TD
    classDef inputStyle fill:#2D3748,stroke:#4A5568,stroke-width:2px,color:#fff;
    classDef stage1Style fill:#2B6CB0,stroke:#2C5282,stroke-width:2px,color:#fff;
    classDef stage2Style fill:#319795,stroke:#285E61,stroke-width:2px,color:#fff;
    classDef stage3Style fill:#4C51BF,stroke:#3C366B,stroke-width:2px,color:#fff;
    classDef stage4Style fill:#6B46C1,stroke:#553C9A,stroke-width:2px,color:#fff;
    classDef outputStyle fill:#276749,stroke:#1C4532,stroke-width:2px,color:#fff;

    subgraph Inputs["输入源图"]
        IN["高分辨率海报 / AI 生成图档<br/>(PNG / JPG)"]:::inputStyle
    end

    subgraph S1["阶段 1：分辨率把关、QR 解码与 2D 切片 (inspect_image.py)"]
        INS["尺寸检查、OpenCV QR 解码与自适应 2D 切片<br/>(沿留白缝隙切出 1536 px 高清图块，支持竖/横/大方图)"]:::stage1Style
    end

    subgraph S2["阶段 2：Trace-First 前景与 QR 矢量提取 (trace_region.py)"]
        LOGO["Logo、图标、标题与清晰文字 (stroke >= 2.8px)<br/>(渐变去背 + 自动 2x/4x 超采样 + VTracer + 保真度把关)"]:::stage2Style
        QR["QR Code 黑白方块<br/>(90 度锐利直角多边形)"]:::stage2Style
    end

    subgraph S3["阶段 3：分层重建与一站式定稿验证 (finalize_svg.py)"]
        LAY["图层化矢量重建<br/>(300 DPI 物理 mm 尺寸 + 渐变 + 卡片)"]:::stage3Style
        FIN["一次完成：碰撞检查 + 转曲 + 3mm 出血 + 双层视觉差异与 QR 把关<br/>(FontTools 零文字 + resvg-py 渲染与差异热图验证)"]:::stage3Style
        LAY --> FIN
    end

    subgraph S4["阶段 4：CMYK PDF/X-1a 转档与体检 (export_cmyk_pdf.py)"]
        CMYK["Ghostscript PDF/X-1a + pikepdf 自动体检<br/>(PDF 1.3 + DeviceCMYK + 100% K + TrimBox/BleedBox)"]:::stage4Style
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

### 我们面临了哪些真实挑战？如何解决？

1. **长海报或超大展板直接看会糊，硬切又容易把字切一半**
   - *解法*：`inspect_image.py` 与 `finalize_svg.py` 保持 `<= 1800 px` 小图单张不切，大图按**出血前裁切尺寸**搭配 `1.25×` 短边保护算出 2D 网格（`1×N` / `M×1` / `N×N`，每块 `1536 px`），在预计切线 `±12%` 范围内校验留白缝隙能量（无干净留白时拒绝切分短轴），并附带 `8%` 重叠缓冲。
2. **换字体易破坏品牌识别与字距行距，直接描渐变又会色阶断层**
   - *解法*：采用**光学三分法／Trace-First 策略**——平滑渐变背景保留原生 SVG（零断层且支持 `3 mm` 出血），而**所有清晰前景元素（Logo、图标、主副标题与笔画 `>= 2.8 px` 的清晰正文）默认直接走 `trace_region.py` 描绘**。支持纯色／2D 平面渐变自动去背、RGBA 50% 抗锯齿切分、`2×`/`4×` 超采样、`vtracer` 堆叠样条、子像素笔画宽度检测（`< 2.8 px` 告警）以及 `resvg-py` 保真度校验（`IoU`/`AreaRatio`/`MAE`）与自动校准；QR Code 采用 90° 锐利多边形并验证扫描。
3. **极小字与 AI 模糊字回退：跨平台多语系 CJK 与品牌字体对齐**
   - *解法*：仅在 `stroke < 2.8 px` 或原图模糊／含 AI 伪字时回退至 `outline_svg_text.py`（`fonttools` + `uharfbuzz`）。支持 `--font-dir` 品牌字体目录、Sans／Serif（自动缓存 `Noto Sans CJK` / `Noto Serif CJK`）、4 档字重（`300`/`400`/`500`/`700`）与 `textLength` 行宽自动校准，并排除符号字体、按实际文字校验简繁日韩 `cmap` 覆盖率（`>= 90%`）。
4. **描图框切太宽误吃旁边文字导致重影，以及全页排版偏移难察觉**
   - *解法*：`finalize_svg.py` 内建描图群组与文字外框的碰撞检测，并支持 `--source-image` 双层视觉差异比对（Tier 1 严格校验 Logo/QR 区域保真度，Tier 2 柔化网格校验全页结构布局并生成 `<stem>_diff.png` 红色差异热图），与 2D 高清切片和 QR 验证一并作为导出 PDF 前的把关环节。
5. **SVG 无 CMYK、黑字变四色黑、Linux Ghostscript 权限与出差误选地区标准**
   - *解法*：`export_cmyk_pdf.py` 兼容 Debian `colord` ICC 配置文件并为 Ghostscript 10.08+ 自动附加 `--permit-file-read` 转 PDF/X-1a（PDF 1.3），将四色黑规范化为纯黑 `100% K`，通过 `pikepdf` 写入 `TrimBox`/`BleedBox`、自动补嵌 `/GTS_PDFX` `/OutputIntents` 并执行零 Java 体检（`OutputIntents`、0 字体、0 RGB、0 `/SMask`、TAC 与极细线检查）；`--region auto` 采“语系优先＋时区冲突提示”。
6. **无浏览器服务器与写实照片处理**
   - *解法*：预览采用免浏览器 `resvg-py`，PDF 支持 `cairosvg` 备援；整张写实照片直接阻挡，混合版面局部照片绝不描图并先询问用户。

---

## 环境需求与授权协议

- **[uv](https://docs.astral.sh/uv/)**（按需加载 Python 依赖，无需 Rust）
- **Google Chrome / Chromium** *(可选；无浏览器时 PDF 使用 `cairosvg` 备援，PNG 预览使用 `resvg-py`)*
- **Ghostscript + ICC Profiles** *(仅导出 CMYK PDF/X-1a 时需要)*：`sudo apt-get install -y ghostscript icc-profiles`（Linux）或 `brew install ghostscript`（macOS）

本项目采用 [MIT License](LICENSE) 开源协议。
