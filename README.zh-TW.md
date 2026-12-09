# Raster to Print (`raster-to-print`)

[![GitHub license](https://img.shields.io/badge/license-MIT-blue.svg)](https://github.com/sylphlin/raster-to-print/blob/main/LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-brightgreen.svg)](https://www.python.org/)
[![VTracer](https://img.shields.io/badge/VTracer-Spline%20Tracing-orange.svg)](https://github.com/visioncortex/vtracer)
[![FontTools + HarfBuzz](https://img.shields.io/badge/FontTools-Text%20Outlining-purple.svg)](https://github.com/fonttools/fonttools)
[![PDF/X-1a](https://img.shields.io/badge/PDF%2FX--1a-DeviceCMYK-red.svg)](https://www.ghostscript.com/)
[![Platform](https://img.shields.io/badge/platform-Linux%20%7C%20macOS-lightgrey.svg)]()

[English (en)](README.md) | [繁體中文 (zh-TW)](README.zh-TW.md) | [简体中文 (zh-CN)](README.zh-CN.md) | [日本語 (ja)](README.ja.md) | [한국어 (ko)](README.ko.md)

---

## 為什麼需要這個 Skill？

### 我們面臨的問題

現在用 AI 幾秒就能生成精美海報、DM 與資訊圖表，但 AI 產出的永遠只有平面點陣圖（`PNG` / `JPG`），**沒有可編輯的原始向量設計檔（`.ai` / `.psd`）**——這也是啟發這個 Skill 的核心起點（同樣適用於手邊遺失原檔、僅剩成品圖的情況）。當你想把這類點陣圖真正送去商業印刷時，常會踩到一連串地雷：

- **直接自動描圖會毀掉細節**：小字糊成一團、公司 Logo 比例走樣、QR Code 掃不出來。
- **印刷廠退件或印壞**：檔案到了印刷廠缺字體跑版、沒留滿版出血裁出白邊、黑色小字與 QR Code 被轉成四色黑套印發虛。

### `raster-to-print` 如何解決？

只要在 Antigravity 用 `@檔案` 指定高解析原圖，它會自動產出**兩份印刷級檔案**（同時支援 **Linux** 與 **macOS**）：

1. **可進 Illustrator 微調的純向量 SVG**（`<name>_print_bleed.svg`）：所有文字全轉外框不缺字、公司 Logo 與原版 QR Code 精準還原，並自動補好滿版出血與四角裁切線。
2. **可直接交給印刷廠的印刷用 CMYK PDF**（`<name>_print_cmyk.pdf`）：自動套用對應地區的商業印刷色彩標準，並完成印前品質檢查。

---

## 快速開始

### 1. 安裝 Antigravity Plugin

```bash
agy plugin install https://github.com/sylphlin/raster-to-print
```

### 2. 在 Antigravity 中使用

> [!IMPORTANT]
> **請務必使用 `@檔案`（例如 `@poster_highres.png`）或本機檔案路徑來指定圖片。** 切勿直接把圖片拖曳／貼上至聊天視窗中，因為聊天平台會自動將大圖壓縮成低解析小圖，導致細小文字與 QR Code 模糊無法辨識。

直接輸入 `/raster-to-print @poster_highres.png` 就會自動完成文字轉外框、Logo/QR 精準描繪、寫實照片防護、3 mm 滿版出血與裁切線、視覺與 QR 驗證，並匯出通過體檢的 CMYK PDF。

### 可調整參數與預設規格

| 項目 | 預設值 | 可支援選項 |
| :--- | :--- | :--- |
| **輸出格式** | `SVG + PDF` | `SVG + PDF`、`SVG`、`PDF` |
| **滿版出血** | 四周各 **`3 mm`** | 任意 mm 數值（如 `0mm`、`3mm`、`5mm`、`10mm`） |
| **四角裁切線** | `開啟 (on)`（獨立圖層 `layer-crop-marks`，位於出血區外側） | `開啟 (on)`、`關閉 (off)` |
| **區域 / ICC 標準** | `auto`（語系優先：亞洲 `JapanColor`、歐洲 `FOGRA39`、北美 `GRACoL`） | `auto`、`asia`、`eu`、`na` 或自訂 `.icc` 路徑 |

### 常用情境

- **一行快速出圖（全部預設）**：
  ```text
  /raster-to-print @poster_highres.png
  ```
- **明確指定輸出參數**：
  ```text
  /raster-to-print 原圖: @poster_highres.png, 出血: 3mm, 輸出: SVG + PDF
  ```
- **僅產出全外框印刷 SVG（供 Illustrator 微調）**：
  ```text
  /raster-to-print 原圖: @poster_highres.png, 輸出: SVG
  ```
- **大型展架 / 易拉展（自訂出血、關閉裁切線）**：
  ```text
  /raster-to-print 原圖: @rollup_banner.png, 出血: 10mm, 裁切線: 關閉
  ```
- **歐洲印刷標準（`Coated FOGRA39`）**：
  ```text
  /raster-to-print 原圖: @poster_highres.png, ICC: CoatedFOGRA39
  ```

---

## 技術架構與實戰挑戰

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
        CMYK["Ghostscript PDF/X-1a + pikepdf 自動體檢<br/>(PDF 1.3 + DeviceCMYK + 100% K + TrimBox/BleedBox)"]:::stage4Style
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
    FIN --> OUT_SVG
    FIN --> CMYK
    CMYK --> OUT_PDF
```

### 我們面臨了哪些真實挑戰？如何解決？

1. **長海報或超大展板直接看會糊，硬切又容易把字切一半**
   - *挑戰*：Gemini 4 對單張圖片預設有 `1,120 tokens` 上限，整張 `2:5` 長海報或 `8000×8000` 展板直接讀取會被縮成模糊縮圖；但若無腦均分硬切，或因加上出血與裁切線邊距跨過切分門檻，就會把置中標題或小尺寸寬徽章從正中間劈開。
   - *解法*：`inspect_image.py` 與 `finalize_svg.py` 讓寬高皆 `<= 1800 px` 的小圖維持單圖 `1×1` 不切割；大圖改以**出血前裁切尺寸**搭配 `1.25×` 短邊保護計算 2D 網格（`1×N` / `M×1` / `N×N`，每塊對齊 `1536 px`），在預計切線 `±12%` 範圍內驗證留白溝槽能量（找不到乾淨留白時拒絕切分短軸），並加上 `8%` 雙向重疊緩衝。

2. **換字體會破壞品牌識別與字距行距，但直接描漸層又會出現色階斷層**
   - *挑戰*：用系統字體重排 Logo 或大標題容易失去原本字形、字距與行距；但若把平滑漸層背景也丟進描圖，會碎成等高線色塊斷層；小尺寸細字描圖又容易筆畫膨脹或露白縫。
   - *解法*：採用**光學三分法／Trace-First 策略**——平滑背景與漸層保留原生 SVG `<rect>`/`<linearGradient>`（零斷層且可延伸 `3 mm` 出血），而**所有清晰前景元素（Logo、圖示、主副標題與筆畫 `>= 2.8 px` 的清晰內文）皆預設直接走 `trace_region.py` 描繪**。內建純色與 2D 平面漸層自動去背、RGBA 50% 抗鋸齒自適應切分、自動 `2×`/`4×` 次像素超取樣、`vtracer` 堆疊樣條、子像素筆畫寬度檢測（`< 2.8 px` 觸發 `[Traceability WARN]`），以及 `resvg-py` 數學保真度驗證（`IoU`、`AreaRatio`、`MAE`）與單次自動校正。QR Code 採 90° 銳利多邊形並實測掃描。

3. **極小字與 AI 模糊字的最後防線：跨平台多語系 CJK 與品牌字體對齊**
   - *挑戰*：筆畫過細（`stroke < 2.8 px`）或原圖模糊／含 AI 偽字的極小字無法直接描出銳利曲線，必須退回真實字體轉外框；但精簡 Linux 容器往往缺少中日韓字體，或出現字體風格、粗細與行寬偏差。
   - *解法*：`outline_svg_text.py` 使用跨平台 `fonttools` + `uharfbuzz`，支援 `--font-dir` 優先載入使用者品牌字體夾、Sans／Serif 風格切換（自動快取開源 `Noto Sans CJK` / `Noto Serif CJK`）、4 段字重（`300`/`400`/`500`/`700`）與 SVG `textLength` 自動微調字距對齊原圖行寬；並自動排除符號／Emoji 字體、依實際文字辨識語系（簡中／繁中／日文／韓文）與驗證 `cmap` 覆蓋率（`>= 90%`）。

4. **圖示描圖框切太寬導致重影，以及單靠肉眼難以及時抓出排版偏移**
   - *挑戰*：若局部圖示描圖時裁切範圍碰到鄰近文字，該字會同時存在描圖層與文字外框層而印出重影；而全頁漏圖或局部偏移在縮圖預覽下也不易察覺。
   - *解法*：`finalize_svg.py` 在轉外框前自動執行「描圖群組（含縮放矩陣）vs. 文字外框」座標重疊檢查，直接回報重疊像素數方便縮框重描；並可搭配 `--source-image` 執行**雙層視覺差異比對**（Tier 1 嚴格驗證每個描圖 Logo/QR 區塊的 `IoU`/`AreaRatio`/`MAE`、Tier 2 柔化網格比對全頁結構排版，異常時產出三欄式紅色差異熱圖 `<stem>_diff.png`），連同高解析 2D 切片與 QR 驗證一併作為匯出 PDF 前的強制關卡。

5. **SVG 沒有 CMYK、黑字變四色黑毛邊、Linux Ghostscript 權限與跨區印刷規範**
   - *挑戰*：瀏覽器直出 PDF 仍是 RGB；一般 ICC 轉檔會把純黑轉成四色疊印毛邊；新版 Ghostscript 10.08+ 的 `-dSAFER` 會封鎖 ICC 讀取或遺漏 `/OutputIntents`；單靠時區判斷地區也會讓出差設計師選錯標準。
   - *解法*：`export_cmyk_pdf.py` 自動尋找各區 ICC（含 Debian `colord` 內建設定檔）、自動為 Ghostscript 加上 `--permit-file-read` 轉成 PDF/X-1a（PDF 1.3、`DeviceCMYK`）、將四色黑正規化為單色純黑 `100% K`，並透過 `pikepdf` 寫入 `TrimBox`/`BleedBox`、自動補嵌 `/GTS_PDFX` `/OutputIntents` 與執行零 Java 輕量體檢（`OutputIntents`、0 字體、0 RGB、0 `/SMask`、TAC > 320% 與極細線 < 0.25 pt 警告）。`--region auto` 採「語系優先＋時區衝突提示」。

6. **無瀏覽器伺服器環境與寫實照片處理**
   - *挑戰*：精簡 Linux 伺服器常沒安裝 Chrome；寫實攝影圖片也不適合硬轉向量。
   - *解法*：預覽渲染改用免瀏覽器的 `resvg-py`，PDF 中繼輸出支援 `cairosvg` 備援；遇到整張寫實照片直接提醒不適合並阻擋，混合版面中的局部人像／實拍圖絕不跑描圖，會先詢問使用者再決定後續處理。

---

## 環境需求與專案結構

- **[uv](https://docs.astral.sh/uv/)**：執行時自動載入所需的 Python 套件（無需手動 `pip install` 或安裝 Rust）。
- **Google Chrome / Chromium** *(選配；無瀏覽器環境時 PDF 轉檔自動改用 `cairosvg`，PNG 預覽直接使用 `resvg-py`)*。
- **Ghostscript + ICC Profiles** *(選配，僅匯出 CMYK PDF/X-1a 時需要)*：
  - **Linux (Debian/Ubuntu)**：`sudo apt-get install -y ghostscript icc-profiles`
  - **macOS**：`brew install ghostscript`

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
│           ├── inspect_image.py         # 原圖解析度檢查、QR 解碼與自適應 2D 切片
│           ├── trace_region.py          # Trace-First 漸層去背、筆畫寬度檢測、VTracer 與 QR 擷取
│           ├── outline_svg_text.py      # 極小字備援轉外框引擎 (--font-dir、4 段字重、textLength)
│           ├── finalize_svg.py          # 一站式碰撞檢查、轉外框、出血、雙層視覺比對與 QR 把關
│           └── export_cmyk_pdf.py       # Ghostscript CMYK PDF/X-1a 轉檔與 Preflight 檢查
├── tests/
│   └── test_raster_to_print.py  # 切片、Logo 保真度、多語系 CJK 字體與 CMYK PDF 離線單元測試
├── LICENSE
└── README*.md
```

---

## 授權條款

本專案採用 [MIT License](LICENSE) 授權。
