# Raster to Print (`raster-to-print`)

> 將高解析點陣海報、DM 與資訊圖表（`PNG` / `JPG`），自動轉為可進 Adobe Illustrator 微調的 100% 全外框向量 SVG 與印刷廠標準 CMYK PDF/X-1a。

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
      <img src="assets/overview.png" alt="PNG 點陣圖轉全外框向量 SVG 與 CMYK 印刷檔對比" />
      <br />
      <sub><b>輸出總覽</b>：純向量路徑、3 mm 滿版出血、四角裁切線與 CMYK</sub>
    </td>
    <td align="center" width="50%">
      <img src="assets/before-after.png" alt="局部放大 Before / After 對比：字體外框、多色 Logo 與 QR Code" />
      <br />
      <sub><b>局部放大對比</b>：零毛邊字體、無白縫 Logo、90° 銳利 QR Code</sub>
    </td>
  </tr>
</table>

---

## 為什麼需要 `raster-to-print`？

AI 生圖工具（或遺失 `.ai` / `.psd` 原始設計檔時）手邊往往只有一張平面點陣圖（`PNG` / `JPG`）。直接送商業印刷或交給一般自動描圖，常會踩到以下地雷：

| 直接送印／一般描圖的潛在問題 | `raster-to-print` 如何克服 |
| :--- | :--- |
| **印廠缺字體跑版、或描圖後小字糊成色塊** | 採 Trace-First 策略（清晰標題與 `>= 2.8 px` 文字直接描繪保留原字形）；極細小字退回多語系 CJK／`--font-dir` 品牌字體並 **100% 轉為向量外框**（零殘留 `<text>`） |
| **品牌 Logo 比例走樣、相鄰色塊露白縫** | 自動去背（純色／漸層）＋`2×/4×` 超取樣＋`vtracer` 堆疊樣條曲線，並以 `resvg-py` 自動驗證還原保真度 |
| **QR Code 邊緣圓滑化，印出來掃不到** | 獨立以 **90° 銳利直角多邊形**重建，匯出前自動透過 OpenCV 實測解碼 |
| **沒留出血裁出白邊、缺實體尺寸與裁切線** | 自動寫入 300 DPI 實體 `mm` 尺寸、延伸四周滿版出血（預設 `3 mm`）並加上獨立圖層四角裁切線 |
| **RGB 檔案被退件、黑字轉成四色黑套印發虛** | 匯出 `DeviceCMYK` **PDF/X-1a**（支援亞洲 `JapanColor`／歐洲 `FOGRA39`／北美 `GRACoL`），黑字與 QR 自動正規化為單色 **純黑 `100% K`**，並通過 `pikepdf` 印前體檢 |
| **描圖重影難察覺、寫實照片硬轉毀圖** | 轉外框前自動檢查重疊、定稿執行雙層視覺差異熱圖把關；純照片／水彩油畫／3D 自動改走**高解析點陣直印**不強行向量化，局部照片絕不自動描圖 |

在 **Linux** 與 **macOS** 上，一行指令即可產出兩份印刷級交付檔：
1. **`<name>_print_bleed.svg`**：可進 Adobe Illustrator 微調的 100% 全外框純向量檔。
2. **`<name>_print_cmyk.pdf`**：可直接交給印刷廠的商業印刷標準 CMYK PDF/X-1a。

---

## 快速開始

### 1. 安裝 Antigravity Plugin

```bash
agy plugin install https://github.com/sylphlin/raster-to-print
```

> [!NOTE]
> **環境需求**：Python 3.10+ 與 [uv](https://docs.astral.sh/uv/)（自動載入所有 Python 套件，無需手動 `pip install` 或安裝 Rust）。僅在匯出 CMYK PDF/X-1a 時需安裝 Ghostscript 與 ICC Profiles：
> - **macOS**：`brew install ghostscript`
> - **Linux (Debian/Ubuntu)**：`sudo apt-get install -y ghostscript icc-profiles`
> - **瀏覽器（選配）**：無 Chrome / Chromium 時自動改用 `resvg-py` 預覽與 `cairosvg` 轉檔。

### 2. 在 Antigravity 中執行

> [!IMPORTANT]
> **請務必使用 `@檔案`（例如 `@poster_highres.png`）或本機檔案路徑指定原圖。** 切勿直接把圖片拖曳或貼上至聊天視窗，以免平台自動壓縮導致小字與 QR Code 模糊失真。

```text
/raster-to-print @poster_highres.png
```

### 可調整參數

| 項目 | 預設值 | 可支援選項 |
| :--- | :--- | :--- |
| **輸出格式** | `SVG + PDF` | `SVG + PDF`、`SVG`、`PDF` |
| **滿版出血** | 四周各 `3 mm` | 任意 mm 數值（如 `0mm`、`3mm`、`5mm`、`10mm`） |
| **四角裁切線** | `開啟 (on)`（獨立圖層 `layer-crop-marks`，位於出血區外側） | `開啟 (on)`、`關閉 (off)` |
| **區域 / ICC 標準** | `auto`（語系優先：亞洲 `JapanColor`、歐洲 `FOGRA39`、北美 `GRACoL`） | `auto`、`asia`、`eu`、`na` 或自訂 `.icc` 路徑 |

### 常用情境

- **一行快速出圖（全部預設）**：
  ```text
  /raster-to-print @poster_highres.png
  ```
- **明確指定亞洲印刷標準（`JapanColor`）**：
  ```text
  /raster-to-print 原圖: @poster_highres.png, 區域: asia, 出血: 3mm, 輸出: SVG + PDF
  ```
- **僅產出全外框印刷 SVG（供 Illustrator 微調）**：
  ```text
  /raster-to-print 原圖: @poster_highres.png, 輸出: SVG
  ```
- **大型展架 / 易拉展（自訂 10 mm 出血、關閉裁切線）**：
  ```text
  /raster-to-print 原圖: @rollup_banner.png, 區域: asia, 出血: 10mm, 裁切線: 關閉
  ```
- **歐洲印刷標準（`Coated FOGRA39`）**：
  ```text
  /raster-to-print 原圖: @poster_highres.png, ICC: CoatedFOGRA39
  ```

> [!TIP]
> 若系統語系設為英文（`en_US`），但檔案需交給台灣、日本或其他亞洲印刷廠，建議加上 `區域: asia` 或 `ICC: JapanColor` 以明確鎖定亞洲印刷色彩標準。

---

## 適用素材與防呆規則

| 素材類型 | 支援狀態 | 處理方式 |
| :--- | :--- | :--- |
| AI 活動海報、宣傳 DM、資訊圖表、One-Pager、大型易拉展（如 `2:5`） | ✅ 最適合 | 完整執行 Trace-First 向量化、滿版出血與 CMYK PDF/X-1a 匯出 |
| 遺失 `.ai` / `.psd` 原檔的高解析成品圖 | ✅ 支援 | 重建可編輯分層 SVG 與印刷用 PDF |
| 含局部人像／商品實拍圖的混合版面 | ✅ 混合印前 | 照片區保留原畫質高解析點陣底層絕不自動描圖，僅將頂層 Logo、文字與 QR 轉為純向量 |
| 純寫實攝影、水彩／油畫／顆粒筆觸插畫、寫實 3D 渲染 | ✅ 點陣直印 | 不強行向量化，自動改走 `export_cmyk_pdf.py` 產出含 `3 mm` 鏡像出血與 `100% K` 裁切線的 **CMYK PDF/X-1a**（可選 300 DPI CMYK TIFF，並回報 300/150 DPI 建議最大尺寸） |
| 低解析度或經聊天框壓縮的縮圖 | ❌ 主動阻擋 | 停下並提示改以 `@檔案` 或本機高解析原圖路徑重新輸入 |

*(附註：極細小字 `stroke < 2.8 px` 或原圖模糊字會自動退回字體轉外框；若內文含罕見商用字體，可透過 `--font-dir` 指定品牌字體夾，或以產出的 SVG 進 Illustrator 微調。)*

---

## 處理流程

```mermaid
flowchart TD
    classDef inputStyle fill:#2D3748,stroke:#4A5568,stroke-width:2px,color:#fff;
    classDef stage1Style fill:#2B6CB0,stroke:#2C5282,stroke-width:2px,color:#fff;
    classDef stage2Style fill:#319795,stroke:#285E61,stroke-width:2px,color:#fff;
    classDef stage3Style fill:#4C51BF,stroke:#3C366B,stroke-width:2px,color:#fff;
    classDef stage4Style fill:#6B46C1,stroke:#553C9A,stroke-width:2px,color:#fff;
    classDef outputStyle fill:#276749,stroke:#1C4532,stroke-width:2px,color:#fff;

    subgraph Inputs["輸入來源圖檔"]
        IN["高解析海報 / AI 生成圖檔<br/>(PNG / JPG)"]:::inputStyle
    end

    subgraph S1["階段 1：解析度把關、QR 解碼與 2D 切片 (inspect_image.py)"]
        INS["尺寸檢查、OpenCV QR 解碼與自適應 2D 切片<br/>(沿留白縫隙切出 1536 px 高解析圖塊，支援直/橫/大方圖)"]:::stage1Style
    end

    subgraph S2["階段 2：Trace-First 前景與 QR 向量擷取 (trace_region.py)"]
        LOGO["Logo、圖示、標題與清晰文字 (stroke >= 2.8px)<br/>(漸層去背 + 自動 2x/4x 超取樣 + VTracer + 保真度把關)"]:::stage2Style
        QR["QR Code 黑白方塊<br/>(90 度銳利直角多邊形)"]:::stage2Style
    end

    subgraph S3["階段 3：分層重建與一站式定稿驗證 (finalize_svg.py)"]
        LAY["圖層化向量重建<br/>(300 DPI 實體 mm 尺寸 + 漸層 + 卡片)"]:::stage3Style
        FIN["一次完成：碰撞檢查 + 轉外框 + 3mm 出血 + 雙層視覺差異與 QR 把關<br/>(FontTools 零文字 + resvg-py 渲染與差異熱圖驗證)"]:::stage3Style
        LAY --> FIN
    end

    subgraph S4["階段 4：CMYK PDF/X-1a 轉檔與體檢 (export_cmyk_pdf.py)"]
        CMYK["Ghostscript PDF/X-1a + pikepdf 體檢 / CMYK TIFF<br/>(支援向量 SVG 與點陣直印 3 mm 鏡像出血 + TrimBox/BleedBox)"]:::stage4Style
    end

    subgraph Deliverables["最終印刷交付產物"]
        OUT_SVG["可編輯印刷用 SVG<br/>(<name>_print_bleed.svg)"]:::outputStyle
        OUT_PDF["可直接送印 CMYK PDF/X-1a<br/>(<name>_print_cmyk.pdf)"]:::outputStyle
    end

    IN --> INS
    INS --> LOGO
    INS --> QR
    INS -. "攝影 / 繪畫 / 3D 直印" .-> CMYK
    LOGO --> LAY
    QR --> LAY
    FIN --> OUT_SVG
    FIN --> CMYK
    CMYK --> OUT_PDF
```

---

## 專案結構

```text
raster-to-print/
├── plugin.json                  # Antigravity Plugin 描述檔
├── assets/
│   ├── logo.svg                 # Plugin 向量圖示
│   ├── overview.png             # 輸出總覽預覽圖
│   └── before-after.png         # 局部放大 Before / After 對比圖
├── rules/
│   └── AGENTS.md                # 封裝之用戶端執行規範
├── skills/
│   └── raster-to-print/
│       ├── SKILL.md             # Agent Skill 規範檔
│       └── scripts/
│           ├── inspect_image.py         # 原圖解析度檢查、QR 解碼與自適應 2D 切片
│           ├── trace_region.py          # Trace-First 漸層去背、筆畫寬度檢測、VTracer 與 QR 擷取
│           ├── outline_svg_text.py      # 極小字備援轉外框引擎 (--font-dir、4 段字重、textLength)
│           ├── finalize_svg.py          # 一站式碰撞檢查、轉外框、出血、雙層視覺比對與 QR 把關
│           └── export_cmyk_pdf.py       # CMYK PDF/X-1a（SVG 與點陣直印）、CMYK TIFF 與 Preflight 檢查
├── tests/
│   └── test_raster_to_print.py  # 切片、Logo 保真度、多語系 CJK 字體與 CMYK PDF 離線單元測試
├── LICENSE
└── README*.md
```

---

## 授權條款

本專案採用 [MIT License](LICENSE) 授權。
