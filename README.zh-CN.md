# Raster to Print (`raster-to-print`)

> 将高分辨率位图海报、宣传单与信息图（`PNG` / `JPG`），自动转为可进 Adobe Illustrator 微调的 100% 全转曲矢量 SVG 与印刷厂标准 CMYK PDF/X-1a。

[![GitHub license](https://img.shields.io/badge/license-MIT-blue.svg)](https://github.com/sylphlin/raster-to-print/blob/main/LICENSE)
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
| **品牌 Logo 比例走样、相邻色块露白缝** | 自动去背（纯色／渐变）＋`2×/4×` 超采样＋`vtracer` 堆叠样条曲线，并以 `resvg-py` 自动验证还原保真度 |
| **QR Code 边缘圆滑化，印出来扫不到** | 独立以 **90° 锐利直角多边形**重建，导出前自动通过 OpenCV 实测解码 |
| **没留出血裁出白边、缺物理尺寸与裁切线** | 自动写入 300 DPI 物理 `mm` 尺寸、延伸四周满版出血（默认 `3 mm`）并加上独立图层四角裁切线 |
| **RGB 文件被退件、黑字转成四色黑套印发虚** | 导出 `DeviceCMYK` **PDF/X-1a**（支持亚洲 `JapanColor`／欧洲 `FOGRA39`／北美 `GRACoL`），黑字与 QR 自动规范化为单色 **纯黑 `100% K`**，并通过 `pikepdf` 印前体检 |
| **描图重影难察觉、写实照片硬转毁图** | 转曲前自动检查重叠、定稿执行双层视觉差异热图把关；纯照片／水彩油画／3D 自动改走**高分辨率位图直印**不强行矢量化，局部照片绝不自动描图 |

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
| 纯写实摄影、水彩／油画／颗粒笔触插画、写实 3D 渲染 | ✅ 位图直印 | 不强行矢量化，自动改走 `export_cmyk_pdf.py` 产出含 `3 mm` 镜像出血与 `100% K` 裁切线的 **CMYK PDF/X-1a**（可选 300 DPI CMYK TIFF，并汇报 300/150 DPI 建议最大尺寸） |
| 低分辨率或经聊天框压缩的缩略图 | ❌ 主动阻挡 | 停下并提示改以 `@文件` 或本地高分辨率原图路径重新输入 |

*(附注：极细小字 `stroke < 2.8 px` 或原图模糊字会自动退回字体转曲；若正文含罕见商用字体，可通过 `--font-dir` 指定品牌字体目录，或用产出的 SVG 进 Illustrator 微调。)*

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
        CMYK["Ghostscript PDF/X-1a + pikepdf 体检 / CMYK TIFF<br/>(支持矢量 SVG 与位图直印 3 mm 镜像出血 + TrimBox/BleedBox)"]:::stage4Style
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
├── rules/
│   └── AGENTS.md                # 封装的客户端执行规范
├── skills/
│   └── raster-to-print/
│       ├── SKILL.md             # Agent Skill 规范文件
│       └── scripts/
│           ├── inspect_image.py         # 原图分辨率检查、QR 解码与自适应 2D 切片
│           ├── trace_region.py          # Trace-First 渐变去背、笔画宽度检测、VTracer 与 QR 提取
│           ├── outline_svg_text.py      # 极小字回退转曲引擎 (--font-dir、4 档字重、textLength)
│           ├── finalize_svg.py          # 一站式碰撞检查、转曲、出血、双层视觉比对与 QR 把关
│           └── export_cmyk_pdf.py       # CMYK PDF/X-1a（SVG 与位图直印）、CMYK TIFF 与 Preflight 检查
├── tests/
│   └── test_raster_to_print.py  # 切片、Logo 保真度、多语系 CJK 字体与 CMYK PDF 离线单元测试
├── LICENSE
└── README*.md
```

---

## 开源协议

本项目采用 [MIT License](LICENSE) 开源协议。
