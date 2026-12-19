# Raster to Print (`raster-to-print`)

> 將高解析點陣海報、DM 與資訊圖表（`PNG` / `JPG`），自動轉為可進 Adobe Illustrator 微調的 100% 全外框向量 SVG 與印刷廠標準 CMYK PDF/X-1a。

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
| **品牌 Logo 變形、內部白眼高光被挖空或色塊露白縫** | 邊界 Flood-Fill 與漸層去背（完整保留內部純白高光與淺奶油色外緣）＋`2×/4×` 超取樣＋`vtracer` 堆疊樣條曲線，並以 `resvg-py` 自動驗證保真度 |
| **QR Code 邊緣圓滑化、遺失中心品牌 Logo 或印出來掃不到** | 支援一般與品牌 Logo QR Code 以 **90° 銳利直角多邊形**描繪（`--sharp`，保留中心 Logo 與品牌色彩），並透過 `zxing-cpp`（OpenCV 備援）自動比對原圖與成品的解碼內容一致性 |
| **沒留出血裁出白邊、大圖比例失真或缺少貼紙刀模線** | 寫入實體 `mm` 尺寸（支援 `--fit contain|cover`、視距 DPI、超 `5080 mm` 自動縮比例）、延伸滿版出血（預設 `3 mm`）、四角裁切線與選配純向量 `--die-cut-mm` 刀模線 |
| **RGB 被退件、PDF 點陣遭有損壓縮、或黑字變四色黑** | 匯出無損 `FlateEncode` `DeviceCMYK` **PDF/X-1a**（亞洲 `JapanColor`／歐洲 `FOGRA39`／北美 `GRACoL`，並含 Ghostscript `default_cmyk.icc` 備援），黑字與 QR 正規化為 **純黑 `100% K`** 並通過 `pikepdf` 體檢 |
| **品牌 CIS 細微跑版、Mascot 眼睛／線條走樣、文字遺漏或 PDF 轉檔失真** | 透過 `verify_print.py` 貫穿 SVG 與**最終 CMYK PDF TrimBox 實測回渲染**（原解析度 CIS 鎖定、全圖細網格最差區塊 SSIM/Edge F1、P95 邊界位移、品牌色留存、防遺漏連通塊與 200–300% `_audit_sheet.png` 審查總表） |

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
> - **Windows**：請透過 **WSL2** 執行（比照上方 Linux 安裝步驟）。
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
| 純寫實攝影、柔邊 2.5D 插畫、水彩／油畫／顆粒筆觸、3D 渲染 | ✅ 點陣直印 | 不強行向量化；解析度不足時自動透過 `upscale_image.py` 走本機零 API 開源超解析（`ncnn` / `onnxruntime` Real-ESRGAN，離線退回 Lanczos）補齊像素，再由 `export_cmyk_pdf.py` 產出無損 **CMYK PDF/X-1a**（智慧出血、`--fit`、`--die-cut-mm` 刀模線、超 `5080 mm` 縮比例、可選 CMYK TIFF） |
| 低解析度或經聊天框壓縮的縮圖 | ❌ 主動阻擋 | 停下並提示改以 `@檔案` 或本機高解析原圖路徑重新輸入 |

*(附註：極細小字 `stroke < 2.8 px` 或原圖模糊字會自動退回字體轉外框；若內文含罕見商用字體，可透過 `--font-dir` 指定品牌字體夾，或以產出的 SVG 進 Illustrator 微調。)*

---

## 與 Gemini Nano Banana 3 原生向量功能的差異

### 怎麼選？

- **用 Gemini Nano Banana 3**：從 **0→1 創意發想**、生成全新設計稿，或產出網頁、簡報等螢幕顯示用的輕量向量圖。
- **用 `raster-to-print`**：**手邊已有設計稿或點陣成品圖**，需要忠實還原原圖造型與版面、產出可進 Illustrator 微調的全外框純向量 SVG，或直接輸出印刷廠可收件的 CMYK PDF/X-1a。

### 核心差異比較

若直接用 Nano Banana 3 把既有海報轉成 SVG，實務上容易遇到內嵌降解析點陣貼片（非純向量）、Logo 扭曲或被改寫成文字、字體風格不一致、複雜版面受限於 output token 上限，以及文字未轉外框、缺少商業印前規格等問題：

| 比較維度 | Gemini Nano Banana 3（原生 SVG / 8K） | `raster-to-print` |
| :--- | :--- | :--- |
| **適用階段** | **0→1 創意生成**：從零產出全新設計，或製作網頁、簡報等螢幕用輕量向量 | **已有稿件轉完稿**：將現有點陣圖（AI 生圖或遺失原檔）高保真轉為向量與商業印刷檔 |
| **向量純度（PNG 轉 SVG）** | **混合點陣貼片（偽純向量）**：將既有 PNG 轉成 SVG 時，遇到圖示、插畫或 QR Code 等複雜區塊，會將原圖大幅降解析為點陣 PNG 並以 base64 `<image>` 內嵌，再透過 `<clipPath>` 挖洞貼回（甚至重複內嵌多份造成檔案肥大），本質上是「向量外殼＋降解析點陣貼片」 | **100% 純向量路徑**：將既有 PNG 平面設計稿中的 Logo、圖示、標題與 90° 銳利 QR Code 全數轉為真正的向量 `<path>`，做到 **0 張內嵌點陣 `<image>`**（僅含實拍照片的混合版面才刻意保留原解析照片層），結構乾淨無重複貼片 |
| **Logo 與字體還原度** | **Logo 易扭曲或被文字取代**：單輪重新生成路徑，複雜或非標準 Logo 容易筆畫失真，品牌字標也可能直接被改寫成一般 `<text>`。<br>**字體易不一致**：依賴字體檔渲染文字；即使支援自訂字體，實務上手邊常缺原設計師字體（或 AI 生圖本就無對應字體），導致字形風格跑掉 | **Logo 像素級描繪**：採 Trace-First 策略，品牌 Logo 與字標一律直接依原圖描繪路徑並回渲染驗證，保真度高不易變形。<br>**不需原字體也能還原**：清晰文字（`>= 2.8 px`）直接描繪保留原字形與字距；僅極細小字退回字體補建 |
| **複雜海報與大圖輸出** | **受單輪 token 上限約束**：模型 output token 有上限（目前 65k tokens），多元素複雜海報無法全部以純向量生成，超出時容易截斷壞檔、漏字或退回點陣貼片。<br>**大圖印刷解析度有上限**：轉檔 SVG 內的降解析點陣貼片放大即起鋸齒或馬賽克；改走純點陣路線亦受解析度上限限制（目前 8K，以 3:4 `7,008 × 9,344 px` 計），300 DPI 精印約 `59 × 79 cm`（略小於 A1），150 DPI 展場輸出約 `119 × 158 cm`（約接近 2A0，仍不足以應付 3 至 6 公尺舞台背板或大型戶外輸出） | **無單輪 token 上限**：`trace_region.py --out` 將龐大向量片段直接寫入磁碟，Agent 僅需撰寫輕量骨架 SVG（`data-include`），再由 `finalize_svg.py` / `assemble_svg.py` 在本機零 token 組裝，多元素複雜版面都能完整轉成純向量。<br>**純向量無印刷尺寸上限**：全元件皆為純向量路徑，理論上沒有實體尺寸極限，無論 A0、數公尺舞台背板或戶外大型輸出都能等比無損放大 |
| **商業印前規格** | **文字未轉外框，無法直接送印**：原生 SVG 保留可編輯 `<text>` 與雲端字體參照（如 `@import` Google Fonts），離線 Illustrator 或印刷廠開啟易缺字跑版。<br>**缺少實體排版規格**：僅輸出數位 RGB 格式，不含實體 `mm` 尺寸、滿版出血與四角裁切線。<br>**無 CMYK 印前封裝與體檢**：不支援地區印刷 ICC、純黑 `100% K` 正規化，也無 PDF/X-1a 匯出與送印前自動檢查 | **100% 文字轉為外框路徑**：無論直接描繪或字體補建的文字皆全數轉為向量路徑（驗收 0 個殘留 `<text>`），送印絕不缺字跑版。<br>**內建實體與出血規格**：自動寫入 300 DPI 實體 `mm` 尺寸、滿版出血（預設 `3 mm`）與獨立圖層四角裁切線。<br>**完整 CMYK 印前封裝與體檢**：直接匯出地區標準（`JapanColor`／`FOGRA39`／`GRACoL`）CMYK PDF/X-1a，黑字與 QR 正規化為純黑 `100% K`，並通過 `pikepdf` 自動印前體檢 |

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

    subgraph S1["階段 1：解析度把關、多策略 QR 解碼與 2D 切片 (inspect_image.py)"]
        INS["尺寸檢查、zxing-cpp/OpenCV 多尺度 QR 解碼與 JSON 清單 + 自適應 2D 切片<br/>(沿留白縫隙切出 1536 px 高解析圖塊，支援直/橫/大方圖)"]:::stage1Style
    end

    subgraph S2["階段 2：Trace-First 前景與品牌 QR 向量擷取 (trace_region.py)"]
        LOGO["Logo、圖示、標題與清晰文字 (stroke >= 2.8px)<br/>(漸層去背 + 2x/4x 超取樣 + VTracer --out 寫檔 + 保真度把關)"]:::stage2Style
        QR["一般與品牌 Logo QR Code<br/>(--sharp 90 度銳利多邊形 + 保留中心 Logo -> .svgfrag)"]:::stage2Style
    end

    subgraph S3["階段 3：輕量骨架 SVG 與一站式組裝定稿驗證 (assemble_svg.py / finalize_svg.py)"]
        LAY["輕量可編輯骨架 SVG<br/>(300 DPI 實體 mm 尺寸 + 漸層 + data-include 片段參照)"]:::stage3Style
        FIN["一次完成：自動組裝 + 碰撞檢查 + 轉外框 + 3mm 出血 + 視覺差異與 QR 一致性把關<br/>(FontTools 零文字 + resvg-py 差異熱圖 + 原圖/成品 QR 比對)"]:::stage3Style
        LAY --> FIN
    end

    subgraph S4["階段 4：本機升頻、CMYK PDF/X-1a 與最終校樣驗證 (upscale_image.py / export_cmyk_pdf.py / verify_print.py)"]
        CMYK["本機 Real-ESRGAN ONNX/ncnn 升頻 + 無損 PDF/X-1a + TrimBox 回渲染終極驗收<br/>(智慧出血、刀模線、超 5080 mm 縮比例 + CIS/Mascot 邊緣位移防遺漏審查總表)"]:::stage4Style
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
├── skills/
│   └── raster-to-print/
│       ├── SKILL.md             # Agent Skill 規範檔
│       └── scripts/
│           ├── inspect_image.py         # 解析度與漸層體檢、視距 DPI 試算、QR 解碼與一致比對、2D 切片
│           ├── trace_region.py          # Flood-Fill/漸層去背、VTracer、結構感知 QR 向量重建 (--mode qr-reconstruct)
│           ├── assemble_svg.py          # 本機零 token SVG 片段組裝工具 + 本地 <image> 自動 Data URI 內嵌
│           ├── outline_svg_text.py      # 多語系 cmap 備援轉外框引擎 (--cjk-variant、--font-dir、.notdef 檢查、-o)
│           ├── finalize_svg.py          # 自動組裝、轉外框、--preset A0..A5 跨比例延展、出血、審查表與 QR 一致性
│           ├── upscale_image.py         # 本機零 API 開源超解析（ncnn/ONNX Real-ESRGAN、無縫分塊、QR 護欄）
│           ├── verify_print.py          # 端對端 CIS/Mascot/PDF TrimBox 保真驗證（跨比例對齊、--ignore-region）
│           └── export_cmyk_pdf.py       # 無損 CMYK PDF/X-1a（--preset、--fit auto、真向量 Preflight、ICC 警示與刀模）
├── tests/
│   └── test_raster_to_print.py  # 切片、Flood-Fill、組裝、QR、本機升頻、刀模線、端對端驗證與 CMYK PDF 測試
└── README*.md
```
