# Raster to Print (`raster-to-print`)

> 将高分辨率位图海报、宣传单与信息图（`PNG` / `JPG`），自动转为可进 Adobe Illustrator 微调的 100% 全转曲矢量 SVG 与印刷厂标准 CMYK PDF/X-1a。

[![Python 3.10+](https://img.shields.io/badge/python-3.10+-brightgreen.svg)](https://www.python.org/)
[![VTracer](https://img.shields.io/badge/VTracer-Spline%20Tracing-orange.svg)](https://github.com/visioncortex/vtracer)
[![FontTools + HarfBuzz](https://img.shields.io/badge/FontTools-Text%20Outlining-purple.svg)](https://github.com/fonttools/fonttools)
[![PDF/X-1a](https://img.shields.io/badge/PDF%2FX--1a-DeviceCMYK-red.svg)](https://www.ghostscript.com/)
[![Platform](https://img.shields.io/badge/platform-Linux%20%7C%20macOS-lightgrey.svg)]()

[English (en)](README.md) | [繁體中文 (zh-TW)](README.zh-TW.md) | [简体中文 (zh-CN)](README.zh-CN.md) | [日本語 (ja)](README.ja.md) | [한국어 (ko)](README.ko.md)

<table>
  <tr>
    <td align="center" width="50%">
      <img src="assets/overview.png" alt="PNG 位图转全转曲矢量 SVG 与 CMYK 印刷文件对比" />
      <br />
      <sub><b>输出总览</b>：纯矢量路径、3 mm 满版出血、四角裁切线与 CMYK</sub>
    </td>
    <td align="center" width="50%">
      <img src="assets/before-after.png" alt="局部放大 Before / After 对比：文字轮廓、多色 Logo 与 QR Code" />
      <br />
      <sub><b>局部放大对比</b>：零毛边文字、无白缝 Logo、90° 锐利 QR Code</sub>
    </td>
  </tr>
</table>

---

## 为什么需要 `raster-to-print`？

AI 图像生成工具（或丢失 `.ai` / `.psd` 原始设计源文件时）手边往往只有一张平面位图（`PNG` / `JPG`）。直接送商业印刷或交给一般自动描图，常会踩到以下地雷：

| 直接送印／一般描图的潜在问题 | `raster-to-print` 如何克服 |
| :--- | :--- |
| **印厂缺字体跑版、或描图后小字糊成色块** | 采用 Trace-First 策略（清晰标题与 `>= 2.8 px` 文字直接描绘保留原字形）；极细小字退回多语系 CJK／`--font-dir` 品牌字体并 **100% 转为矢量轮廓**（全转曲、零残留 `<text>`） |
| **品牌 Logo 变形、内部白眼高光被挖空或色块露白缝** | 边界 Flood-Fill 与渐变去背（完整保留内部纯白高光与浅奶油色外缘）＋`2×/4×` 超采样＋`vtracer` 堆叠样条曲线，并以 `resvg-py` 自动验证保真度 |
| **QR Code 边缘圆滑化、丢失中心品牌 Logo 或印出来扫不到** | 支持普通与品牌 Logo QR Code 以 **90° 锐利直角多边形**描绘（`--sharp`，保留中心 Logo 与品牌色彩），并通过 `zxing-cpp`（OpenCV 回退）自动比对原图与成品的解码内容一致性 |
| **没留出血裁出白边、大图比例失真或缺少贴纸刀模线** | 写入物理 `mm` 尺寸（支持 `--fit contain|cover`、视距 DPI、超 `5080 mm` 自动缩比例）、延伸满版出血（默认 `3 mm`）、四角裁切线与选配纯矢量 `--die-cut-mm` 刀模线 |
| **RGB 被退件、PDF 位图遭有损压缩、或黑字变四色黑** | 导出无损 `FlateEncode` `DeviceCMYK` **PDF/X-1a**（亚洲 `JapanColor`／欧洲 `FOGRA39`／北美 `GRACoL`，并含 Ghostscript `default_cmyk.icc` 回退），黑字与 QR 规范化为 **纯黑 `100% K`** 并通过 `pikepdf` 体检 |
| **品牌 CIS 细微跑版、Mascot 眼睛／线条走样、文字遗漏或 PDF 转档失真** | 通过 `verify_print.py` 贯穿 SVG 与**最终 CMYK PDF TrimBox 实测回渲染**（原分辨率 CIS 锁定、全图细网格最差区块 SSIM/Edge F1、P95 边界位移、品牌色留存、防遗漏连通块与 200–300% `_audit_sheet.png` 审查总表） |

在 **Linux** 与 **macOS** 上，一行指令即可产出两份印刷级交付文件：
1. **`<name>_print_bleed.svg`**：可进 Adobe Illustrator 微调的 100% 全转曲纯矢量文件。
2. **`<name>_print_cmyk.pdf`**：可直接交给印刷厂的商业印刷标准 CMYK PDF/X-1a。

---

## 快速开始

### 1. 安装 Antigravity Plugin

```bash
agy plugin install https://github.com/sylphlin/raster-to-print
```

> [!NOTE]
> **环境需求**：Python 3.10+ 与 [uv](https://docs.astral.sh/uv/)（按需自动加载所有 Python 依赖，无需手动 `pip install` 或安装 Rust）。仅在导出 CMYK PDF/X-1a 时需要安装 Ghostscript 与 ICC Profiles：
> - **macOS**：`brew install ghostscript`
> - **Linux (Debian/Ubuntu)**：`sudo apt-get install -y ghostscript icc-profiles`
> - **Windows**：请通过 **WSL2** 运行（参照上方 Linux 安装步骤）。
> - **浏览器（可选）**：无 Chrome / Chromium 时自动改用 `resvg-py` 预览与 `cairosvg` 转档。

### 2. 在 Antigravity 中执行

> [!IMPORTANT]
> **请务必使用 `@文件`（例如 `@poster_highres.png`）或本地文件路径指定原图。** 切勿直接将图片拖拽或粘贴到聊天窗口，以免平台自动压缩导致小字与 QR Code 模糊失真。

```text
/raster-to-print @poster_highres.png
```

### 可调整参数

| 项目 | 默认值 | 可支持选项 |
| :--- | :--- | :--- |
| **输出格式** | `SVG + PDF` | `SVG + PDF`、`SVG`、`PDF` |
| **满版出血** | 四周各 `3 mm` | 任意 mm 数值（如 `0mm`、`3mm`、`5mm`、`10mm`） |
| **四角裁切线** | `开启 (on)`（独立图层 `layer-crop-marks`，位于出血区外侧） | `开启 (on)`、`关闭 (off)` |
| **区域 / ICC 标准** | `auto`（语系优先：亚洲 `JapanColor`、欧洲 `FOGRA39`、北美 `GRACoL`） | `auto`、`asia`、`eu`、`na` 或自定义 `.icc` 路径 |

### 常用场景

- **一行快速出图（全部默认）**：
  ```text
  /raster-to-print @poster_highres.png
  ```
- **明确指定亚洲印刷标准（`JapanColor`）**：
  ```text
  /raster-to-print 原图: @poster_highres.png, 区域: asia, 出血: 3mm, 输出: SVG + PDF
  ```
- **仅导出全转曲印刷 SVG（供 Illustrator 微调）**：
  ```text
  /raster-to-print 原图: @poster_highres.png, 输出: SVG
  ```
- **大型展架 / 易拉宝（自定义 10 mm 出血、关闭裁切线）**：
  ```text
  /raster-to-print 原图: @rollup_banner.png, 区域: asia, 出血: 10mm, 裁切线: 关闭
  ```
- **欧洲印刷标准（`Coated FOGRA39`）**：
  ```text
  /raster-to-print 原图: @poster_highres.png, ICC: CoatedFOGRA39
  ```

> [!TIP]
> 若系统语言设为英文（`en_US`），但文件需交给中国大陆、日本或其他亚洲地区的印刷厂，建议加上 `区域: asia` 或 `ICC: JapanColor` 以明确锁定亚洲印刷色彩标准。

---

## 适用素材与防呆规则

| 素材类型 | 支持状态 | 处理方式 |
| :--- | :--- | :--- |
| AI 活动海报、宣传单、信息图、One-Pager、大型易拉宝（如 `2:5`） | ✅ 最适合 | 完整执行 Trace-First 矢量化、满版出血与 CMYK PDF/X-1a 导出 |
| 丢失 `.ai` / `.psd` 源文件的高分辨率成品图 | ✅ 支持 | 重建可编辑分层 SVG 与印刷用 PDF |
| 含局部人像／商品实拍图的混合版面 | ✅ 混合印前 | 照片区保留原画质高分辨率位图底层绝不自动描图，仅将顶层 Logo、文字与 QR 转为纯矢量 |
| 纯写实摄影、柔边 2.5D 插画、水彩／油画／颗粒笔触、3D 渲染 | ✅ 位图直印 | 不强行矢量化；分辨率不足时自动通过 `upscale_image.py` 走本地零 API 开源超分（`ncnn` / `onnxruntime` Real-ESRGAN，离线回退 Lanczos）补齐像素，再由 `export_cmyk_pdf.py` 产出无损 **CMYK PDF/X-1a**（智能出血、`--fit`、`--die-cut-mm` 刀模线、超 `5080 mm` 缩比例、可选 CMYK TIFF） |
| 低分辨率或经聊天框压缩的缩略图 | ❌ 主动阻挡 | 停下并提示改以 `@文件` 或本地高分辨率原图路径重新输入 |

*(附注：极细小字 `stroke < 2.8 px` 或原图模糊字会自动退回字体转曲；若正文含罕见商用字体，可通过 `--font-dir` 指定品牌字体目录，或用产出的 SVG 进 Illustrator 微调。)*

---

## 与 Gemini Nano Banana 3 原生矢量功能的差异

### 怎么选？

- **用 Gemini Nano Banana 3**：从 **0→1 创意发想**、生成全新设计稿，或产出网页、演示文稿等屏幕展示用的轻量矢量图。
- **用 `raster-to-print`**：**手边已有设计稿或位图成品图**，需要忠实还原原图造型与版面、产出可进 Illustrator 微调的全转曲纯矢量 SVG，或直接输出印刷厂可收件的 CMYK PDF/X-1a。

### 核心差异比较

若直接用 Nano Banana 3 把既有海报转成 SVG，实务上容易遇到内嵌降分辨率位图贴片（非纯矢量）、Logo 扭曲或被改写成文字、字体风格不一致、复杂版面受限于 output token 上限，以及文字未转曲、缺少商业印前规格等问题：

| 比较维度 | Gemini Nano Banana 3（原生 SVG / 8K） | `raster-to-print` |
| :--- | :--- | :--- |
| **适用阶段** | **0→1 创意生成**：从零产出全新设计，或制作网页、演示文稿等屏幕用轻量矢量 | **已有稿件转完稿**：将现有位图（AI 生图或丢失源文件）高保真转为矢量与商业印刷档 |
| **矢量纯度（PNG 转 SVG）** | **混合位图贴片（伪纯矢量）**：将既有 PNG 转成 SVG 时，遇到图标、插画或 QR Code 等复杂区块，会将原图大幅降分辨率为位图 PNG 并以 base64 `<image>` 内嵌，再通过 `<clipPath>` 挖洞贴回（甚至重复内嵌多份造成文件肥大），本质上是“矢量外壳＋降分辨率位图贴片” | **100% 纯矢量路径**：将既有 PNG 平面设计稿中的 Logo、图标、标题与 90° 锐利 QR Code 全部转为真正的矢量 `<path>`，做到 **0 张内嵌位图 `<image>`**（仅含实拍照片的混合版面才刻意保留原分辨率照片层），结构干净无重复贴片 |
| **Logo 与字体还原度** | **Logo 易扭曲或被文字取代**：单轮重新生成路径，复杂或非标准 Logo 容易笔画失真，品牌字标也可能直接被改写成普通 `<text>`。<br>**字体易不一致**：依赖字体文件渲染文字；即使支持自定义字体，实务上手边常缺原设计师字体（或 AI 生图本就无对应字体），导致字形风格跑偏 | **Logo 像素级描绘**：采用 Trace-First 策略，品牌 Logo 与字标一律直接依原图描绘路径并回渲染验证，保真度高不易变形。<br>**无需原字体也能还原**：清晰文字（`>= 2.8 px`）直接描绘保留原字形与字距；仅极细小字回退字体补建 |
| **复杂海报与大图输出** | **受单轮 token 上限约束**：模型 output token 有上限（目前 65k tokens），多元素复杂海报无法全部以纯矢量生成，超出时容易截断坏档、漏字或退回位图贴片。<br>**大图印刷分辨率有上限**：转档 SVG 内的降分辨率位图贴片放大即起锯齿或马赛克；改走纯位图路线亦受分辨率上限限制（目前 8K，以 3:4 `7,008 × 9,344 px` 计），300 DPI 精印约 `59 × 79 cm`（略小于 A1），150 DPI 展场输出约 `119 × 158 cm`（约接近 2A0，仍不足以应对 3 至 6 米舞台背板或大型户外输出） | **无单轮 token 上限**：`trace_region.py --out` 将庞大矢量片段直接写入磁盘，Agent 只需编写轻量骨架 SVG（`data-include`），再由 `finalize_svg.py` / `assemble_svg.py` 在本地零 token 组装，多元素复杂版面都能完整转成纯矢量。<br>**纯矢量无印刷尺寸上限**：全元素皆为纯矢量路径，理论上没有物理尺寸极限，无论 A0、数米舞台背板或户外大型输出都能等比无损放大 |
| **商业印前规格** | **文字未转曲，无法直接送印**：原生 SVG 保留可编辑 `<text>` 与云端字体引用（如 `@import` Google Fonts），离线 Illustrator 或印刷厂打开易缺字跑版。<br>**缺少物理排版规格**：仅输出数字 RGB 格式，不含物理 `mm` 尺寸、满版出血与四角裁切线。<br>**无 CMYK 印前封装与体检**：不支持地区印刷 ICC、纯黑 `100% K` 归一化，也无 PDF/X-1a 导出与送印前自动检查 | **100% 文字转为外框路径**：无论直接描绘或字体补建的文字皆全部转为矢量路径（验收 0 个残留 `<text>`），送印绝不缺字跑版。<br>**内置物理与出血规格**：自动写入 300 DPI 物理 `mm` 尺寸、满版出血（默认 `3 mm`）与独立图层四角裁切线。<br>**完整 CMYK 印前封装与体检**：直接导出地区标准（`JapanColor`／`FOGRA39`／`GRACoL`）CMYK PDF/X-1a，黑字与 QR 归一化为纯黑 `100% K`，并通过 `pikepdf` 自动印前体检 |

---

## 处理流程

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

    subgraph S1["阶段 1：分辨率把关、多策略 QR 解码与 2D 切片 (inspect_image.py)"]
        INS["尺寸检查、zxing-cpp/OpenCV 多尺度 QR 解码与 JSON 清单 + 自适应 2D 切片<br/>(沿留白缝隙切出 1536 px 高清图块，支持竖/横/大方图)"]:::stage1Style
    end

    subgraph S2["阶段 2：Trace-First 前景与品牌 QR 矢量提取 (trace_region.py)"]
        LOGO["Logo、图标、标题与清晰文字 (stroke >= 2.8px)<br/>(渐变去背 + 2x/4x 超采样 + VTracer --out 写档 + 保真度把关)"]:::stage2Style
        QR["普通与品牌 Logo QR Code<br/>(--sharp 90 度锐利多边形 + 保留中心 Logo -> .svgfrag)"]:::stage2Style
    end

    subgraph S3["阶段 3：轻量骨架 SVG 与一站式组装定稿验证 (assemble_svg.py / finalize_svg.py)"]
        LAY["轻量可编辑骨架 SVG<br/>(300 DPI 物理 mm 尺寸 + 渐变 + data-include 片段引用)"]:::stage3Style
        FIN["一次完成：自动组装 + 碰撞检查 + 转曲 + 3mm 出血 + 视觉差异与 QR 一致性把关<br/>(FontTools 零文字 + resvg-py 差异热图 + 原图/成品 QR 比对)"]:::stage3Style
        LAY --> FIN
    end

    subgraph S4["阶段 4：本地超分、CMYK PDF/X-1a 与最终校样验证 (upscale_image.py / export_cmyk_pdf.py / verify_print.py)"]
        CMYK["本地 Real-ESRGAN ONNX/ncnn 超分 + 无损 PDF/X-1a + TrimBox 回渲染终极验收<br/>(智能出血、刀模线、超 5080 mm 缩比例 + CIS/Mascot 边缘位移防遗漏审查总表)"]:::stage4Style
    end

    subgraph Deliverables["最终印刷交付产物"]
        OUT_SVG["可编辑印刷用 SVG<br/>(<name>_print_bleed.svg)"]:::outputStyle
        OUT_PDF["可直接送印 CMYK PDF/X-1a<br/>(<name>_print_cmyk.pdf)"]:::outputStyle
    end

    IN --> INS
    INS --> LOGO
    INS --> QR
    INS -. "摄影 / 绘画 / 3D 直印" .-> CMYK
    LOGO --> LAY
    QR --> LAY
    FIN --> OUT_SVG
    FIN --> CMYK
    CMYK --> OUT_PDF
```

---

## 项目结构

```text
raster-to-print/
├── plugin.json                  # Antigravity Plugin 描述文件
├── assets/
│   ├── logo.svg                 # Plugin 矢量图标
│   ├── overview.png             # 输出总览预览图
│   └── before-after.png         # 局部放大 Before / After 对比图
├── skills/
│   └── raster-to-print/
│       ├── SKILL.md             # Agent Skill 规范文件
│       └── scripts/
│           ├── inspect_image.py         # 分辨率与渐变体检、视距 DPI 测算、QR 解码与一致比对、2D 切片
│           ├── trace_region.py          # Flood-Fill/渐变去背、VTracer、结构感知 QR 矢量重建 (--mode qr-reconstruct)
│           ├── assemble_svg.py          # 本地零 token SVG 片段组装工具 + 本地 <image> 自动 Data URI 内嵌
│           ├── outline_svg_text.py      # 多语系 cmap 回退转曲引擎 (--cjk-variant、--font-dir、.notdef 检查、-o)
│           ├── finalize_svg.py          # 自动组装、转曲、--preset A0..A5 跨比例延展、出血、审查表与 QR 一致性
│           ├── upscale_image.py         # 本地零 API 开源超分（ncnn/ONNX Real-ESRGAN、无缝分块、QR 护栏）
│           ├── verify_print.py          # 端到端 CIS/Mascot/PDF TrimBox 保真验证（跨比例对齐、--ignore-region）
│           └── export_cmyk_pdf.py       # 无损 CMYK PDF/X-1a（--preset、--fit auto、真矢量 Preflight、ICC 警示与刀模）
├── tests/
│   └── test_raster_to_print.py  # 切片、Flood-Fill、组装、QR、本地超分、刀模线、端到端验证与 CMYK PDF 测试
└── README*.md
```
