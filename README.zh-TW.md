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

**Raster to Print (`raster-to-print`)** 是一個專為商業印刷設計的 Antigravity Agent Skill，可將高解析度的點陣海報、DM 與資訊圖表（`PNG` / `JPG`）轉換為**印刷級純向量檔案**。流程整合了 **VTracer** 堆疊樣條曲線描圖（避免 Logo 色塊露白縫）、銳利方格 QR Code 保留、跨平台 **FontTools + HarfBuzz** 文字全轉外框（零 `<text>` 殘留）、可調式**滿版出血與四角裁切線**，以及 **Ghostscript + pikepdf** CMYK PDF/X-1a 轉檔與印前自動體檢。

每次執行可產出「**可進 Illustrator 微調的全外框 SVG**」與「**可直接交給印刷廠的 CMYK PDF/X-1a**」，並在 **Linux** 與 **macOS** 上一致運作。

---

## 核心架構與處理流程

```mermaid
flowchart TD
    classDef inputStyle fill:#2D3748,stroke:#4A5568,stroke-width:2px,color:#fff;
    classDef stage1Style fill:#2B6CB0,stroke:#2C5282,stroke-width:2px,color:#fff;
    classDef stage2Style fill:#319795,stroke:#285E61,stroke-width:2px,color:#fff;
    classDef stage3Style fill:#4C51BF,stroke:#3C366B,stroke-width:2px,color:#fff;
    classDef stage4Style fill:#6B46C1,stroke:#553C9A,stroke-width:2px,color:#fff;
    classDef outputStyle fill:#276749,stroke:#1C4532,stroke-width:2px,color:#fff;

    subgraph Inputs["輸入來源圖檔"]
        IN["高解析海報 / DM 原圖<br/>(PNG / JPG)"]:::inputStyle
    end

    subgraph S1["階段 1：解析度把關與 QR 解碼 (inspect_image.py)"]
        INS["像素尺寸檢查與分段裁切<br/>(確認小字清晰度 + OpenCV QR 解碼)"]:::stage1Style
    end

    subgraph S2["階段 2：品牌 Logo 與 QR 向量描繪 (trace_region.py)"]
        LOGO["公司 Logo 與多色圖示<br/>(VTracer 堆疊樣條擬合 — 零白縫)"]:::stage2Style
        QR["QR Code 黑白方塊<br/>(90 度銳利直角多邊形)"]:::stage2Style
    end

    subgraph S3["階段 3：分層向量重繪與文字轉外框 (outline_svg_text.py)"]
        LAY["圖層化向量重建<br/>(300 DPI 實體 mm 尺寸 + 漸層 + 卡片)"]:::stage3Style
        OUTL["跨平台文字全轉外框<br/>(FontTools + HarfBuzz — 無字體依賴)"]:::stage3Style
        LAY --> OUTL
    end

    subgraph S4["階段 4：滿版出血與 CMYK PDF/X-1a (prepare_bleed_svg.py / export_cmyk_pdf.py)"]
        BLEED["滿版出血延伸與裁切標記<br/>(預設 3 mm 出血 + 四角裁切線)"]:::stage4Style
        CMYK["Ghostscript PDF/X-1a + pikepdf 自動體檢<br/>(DeviceCMYK + TrimBox/BleedBox + 零 RGB 檢查)"]:::stage4Style
        BLEED --> CMYK
    end

    subgraph Deliverables["最終印刷交付產物"]
        OUT_SVG["可編輯印刷用 SVG<br/>(<name>_print_bleed.svg)"]:::outputStyle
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

1. **高解析把關與 QR 解碼**：若聊天平台上傳的圖片被自動壓縮（例如寬度僅 400 px），Agent 會立即停止並請您提供本機高解析原圖路徑，避免小字與 QR Code 失真。
2. **Logo 零字體模擬規範**：嚴禁以系統字體替代任何公司 Logo 或合作夥伴字標，一律透過 `vtracer` 從原圖描繪成無白縫的堆疊向量路徑。
3. **跨平台文字全轉外框**：自動將所有 `<text>` 與 `<tspan>` 轉成貝茲曲線 `<path>`，任何系統或印刷廠開啟皆不缺字跑版。
4. **滿版出血與裁切線**：預設向外延伸 **3 mm** 出血並繪製四角裁切線（皆可透過對話參數調整或關閉）。
5. **CMYK PDF/X-1a 與自動體檢（`export_cmyk_pdf.py`）**：轉為 PDF 1.3 `DeviceCMYK`（無 Chrome 時自動改用 `cairosvg` 備援），將四色黑正規化為純黑 `100% K`，寫入 `TrimBox` / `BleedBox`，並以 `pikepdf` 檢查 `OutputIntents`、零字體、零 RGB 與零未扁平化 `/SMask`（無需 Java 環境）。
6. **免瀏覽器預覽渲染（`render_preview.py`）**：透過 `resvg-py` 跨平台將 SVG 渲染為 PNG 進行視覺與 QR Code 掃描驗證。

---

## 專案結構

```text
raster-to-print/
├── plugin.json                  # Antigravity Plugin 描述檔
├── assets/
│   └── logo.svg                 # Plugin 向量圖示
├── rules/
│   └── AGENTS.md                # 封裝之用戶端執行規範
├── skills/
│   └── raster-to-print/
│       ├── SKILL.md             # Agent Skill 規範檔
│       └── scripts/
│           ├── inspect_image.py         # 原圖解析度檢查、分段裁切與 QR 解碼
│           ├── trace_region.py          # VTracer Logo 描圖與銳利 QR 方塊擷取
│           ├── outline_svg_text.py      # 跨平台文字轉外框 (FontTools + HarfBuzz)
│           ├── prepare_bleed_svg.py     # 滿版出血延伸與四角裁切線
│           ├── export_cmyk_pdf.py       # Ghostscript CMYK PDF/X-1a 轉檔與 Preflight 檢查
│           └── render_preview.py        # 免瀏覽器 SVG 轉 PNG 預覽 (resvg-py)
├── LICENSE
├── README.md
├── README.zh-TW.md
├── README.zh-CN.md
├── README.ja.md
└── README.ko.md
```

---

## 安裝方式

### 1. 安裝 Antigravity Plugin

```bash
agy plugin install https://github.com/sylphlin/raster-to-print
```

### 2. 環境需求

- **[uv](https://docs.astral.sh/uv/)**：執行時會自動載入所需的 Python 套件（`vtracer` 具預編譯套件，**不需安裝 Rust**）。
- **Google Chrome / Chromium** *(選配；無瀏覽器環境時 PDF 轉檔自動改用 `cairosvg`，PNG 預覽直接使用 `resvg-py`)*。
- **Ghostscript + ICC Profiles** *(選配，僅匯出 CMYK PDF/X-1a 時需要)*：
  - **Linux (Debian/Ubuntu)**：`sudo apt-get install -y ghostscript icc-profiles`
  - **macOS**：`brew install ghostscript`

---

## Antigravity 使用方式與 Prompt 範例

> [!IMPORTANT]
> **請務必使用 `@檔案`（例如 `@poster_highres.png`）或貼上本機檔案路徑來指定圖片。** 切勿直接把圖片拖曳／貼上至聊天視窗中，因為聊天平台會自動將大圖壓縮成低解析度小圖，導致細小文字與 QR Code 模糊無法辨識。

在 Antigravity 中直接透過自然語言對話或 `/raster-to-print` 即可觸發完整流程。**文字全轉外框、Logo 與 QR Code 原圖描繪、3 mm 滿版出血、四角裁切線，以及亞洲 CMYK PDF/X-1a（`Japan Color 2001 Coated` + `TrimBox`/`BleedBox`）皆為內建預設值**，僅在需要調整規格時才需額外指定：

### 預設規格總覽

直接執行 `/raster-to-print @poster_highres.png` 時，會自動套用以下預設規格：

| 項目 | 預設值 | 可支援選項 |
| :--- | :--- | :--- |
| **輸出格式** | `SVG + PDF`（全外框含出血 SVG + CMYK PDF/X-1a） | `SVG + PDF`、`SVG`、`PDF` |
| **文字轉外框** | 開啟（剩餘 `<text>` 標籤數：`0`） | 預設強制啟用 |
| **Logo / QR 描繪** | Logo 採 `vtracer` 無白縫曲線；QR 採 90° 銳利方格 | 預設啟用（特殊圖示可加 `--force-trace`） |
| **寫實照片防護** | 整張寫實圖直接阻擋；局部小照片禁止轉向量，詢問是否裁切高解析點陣嵌入 | 自動偵測 + 混合版面互動確認 |
| **滿版出血** | 四周各 **`3 mm`** | 任意 mm 數值（如 `0mm`、`3mm`、`5mm`、`10mm`） |
| **四角裁切線** | 開啟（獨立圖層 `layer-crop-marks`，位於出血區外側） | `開啟 (on)`、`關閉 (off)` |
| **區域 / ICC 標準** | `auto`（語系優先：亞洲 `JapanColor`、歐洲 `FOGRA39`、北美 `GRACoL`） | `auto`、`asia`、`eu`、`na` 或自訂 `.icc` 路徑 |
| **PDF 頁面框** | 自動寫入 `TrimBox` 與 `BleedBox` | 預設強制寫入 |
| **印前體檢（Preflight）** | 開啟（PDF 1.3、`OutputIntents`、0 字體、0 RGB、0 `/SMask`、`100% K`、TAC 與極細線檢查） | 預設強制檢查 |

### 情境 1：一行快速出圖（套用全部預設值）

```text
/raster-to-print @poster_highres.png
```

### 情境 2：明確指定輸出參數

```text
/raster-to-print 原圖: @poster_highres.png, 出血: 3mm, 輸出: SVG + PDF
```

### 情境 3：僅產出全外框印刷 SVG（供 Illustrator 微調）

```text
/raster-to-print 原圖: @poster_highres.png, 輸出: SVG
```

### 情境 4：大型展架 / 易拉寶（自訂出血寬度、關閉裁切線）

```text
/raster-to-print 原圖: @rollup_banner.png, 出血: 10mm, 裁切線: 關閉
```

### 情境 5：歐洲印刷標準（使用 `Coated FOGRA39`）

```text
/raster-to-print 原圖: @poster_highres.png, ICC: CoatedFOGRA39
```

---

## 產出檔案說明

以輸入檔 `poster.png` 為例，流程會產出：

1. **`poster_print.svg`**：依 300 DPI 換算實體 `mm` 尺寸的分層純向量 SVG，所有文字皆已轉為 `<path>`（零 `<text>` 標籤）。
2. **`poster_print_bleed.svg`**：含滿版出血延伸與四角裁切線的印刷用 SVG，可直接在 Adobe Illustrator 中開啟編輯。
3. **`poster_print_cmyk.pdf`**：符合 **PDF/X-1a**（PDF 1.3、`DeviceCMYK`）標準的印刷用 PDF，含 `TrimBox` / `BleedBox` 並已通過 Preflight 檢查。

---

## 授權條款

本專案採用 [MIT License](LICENSE) 授權。
