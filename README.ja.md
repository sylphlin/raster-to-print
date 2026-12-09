# Raster to Print (`raster-to-print`)

[![GitHub license](https://img.shields.io/badge/license-MIT-blue.svg)](https://github.com/sylphlin/raster-to-print/blob/main/LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-brightgreen.svg)](https://www.python.org/)
[![VTracer](https://img.shields.io/badge/VTracer-Spline%20Tracing-orange.svg)](https://github.com/visioncortex/vtracer)
[![FontTools + HarfBuzz](https://img.shields.io/badge/FontTools-Text%20Outlining-purple.svg)](https://github.com/fonttools/fonttools)
[![PDF/X-1a](https://img.shields.io/badge/PDF%2FX--1a-DeviceCMYK-red.svg)](https://www.ghostscript.com/)
[![Platform](https://img.shields.io/badge/platform-Linux%20%7C%20macOS-lightgrey.svg)]()

[English (en)](README.md) | [繁體中文 (zh-TW)](README.zh-TW.md) | [简体中文 (zh-CN)](README.zh-CN.md) | [日本語 (ja)](README.ja.md) | [한국어 (ko)](README.ko.md)

---

## なぜこの Skill が必要か？

### 解決したい課題

画像生成 AI を使えばポスターやチラシ、インフォグラフィックを数秒で作れますが、出力されるのはフラットなラスター画像（`PNG` / `JPG`）のみで、**編集可能な元デザインデータ（`.ai` / `.psd`）が存在しません**——これが本 Skill を開発した原点です（元データを紛失した一般画像でも同様です）。そのまま商業印刷へ入稿しようとすると、次の問題が起きがちです。

- **一般的な自動トレースでは細部が崩れる**：小さな文字が潰れ、企業ロゴの形が歪み、QR コードが読み取れなくなります。
- **入稿トラブルが起きやすい**：フォント欠落による文字化け、塗り足し不足による白フチ、黒文字が 4 色掛け合わせになって滲む問題が発生します。

### `raster-to-print` の解決アプローチ

Antigravity で高解像度画像を `@ファイル` で渡すだけで、**Linux / macOS の両環境**でそのまま使える**2種類の印刷用データ**を生成します。

1. **Illustrator で編集できるベクター SVG**（`<name>_print_bleed.svg`）：全文字アウトライン化済み、企業ロゴと QR コードを忠実に再現、塗り足しとトンボ付き。
2. **そのまま入稿できる印刷用 CMYK PDF**（`<name>_print_cmyk.pdf`）：地域の印刷カラー規格を適用し、入稿前チェックも自動実行。

---

## クイックスタート

### 1. インストール

```bash
agy plugin install https://github.com/sylphlin/raster-to-print
```

### 2. Antigravity での使い方

> [!IMPORTANT]
> **画像は必ず `@ファイル`（例：`@poster_highres.png`）またはローカルファイルパスで指定してください。** チャット欄へ直接画像をドラッグ＆ドロップ／貼り付けすると、自動的に低解像度へ圧縮され、小さな文字や QR コードが読み取れなくなります。

`/raster-to-print @poster_highres.png` を実行するだけで、文字のアウトライン化、ロゴ／QR トレース、写真ガード、`3 mm` 塗り足し＋トンボ、視覚／QR 検証、CMYK PDF 出力まで自動で完了します。

### カスタマイズ可能な設定

| 項目 | デフォルト値 | 対応オプション |
| :--- | :--- | :--- |
| **出力形式** | `SVG + PDF` | `SVG + PDF`、`SVG`、`PDF` |
| **塗り足し（Bleed）** | 上下左右 **`3 mm`** | 任意の mm 値（`0mm`、`3mm`、`5mm`、`10mm` 等） |
| **コーナートンボ** | `on`（`layer-crop-marks` レイヤー） | `on`、`off` |
| **地域 / ICC 規格** | `auto`（ロケール優先：アジア `JapanColor`、欧州 `FOGRA39`、北米 `GRACoL`） | `auto`、`asia`、`eu`、`na`、または `.icc` パス指定 |

### 利用シナリオ

- **ワンライン高速変換（デフォルト設定）**：
  ```text
  /raster-to-print @poster_highres.png
  ```
- **出力パラメータを明示指定**：
  ```text
  /raster-to-print 元画像: @poster_highres.png, 塗り足し: 3mm, 出力: SVG + PDF
  ```
- **印刷用 SVG のみ出力（Illustrator 編集用）**：
  ```text
  /raster-to-print 元画像: @poster_highres.png, 出力: SVG
  ```
- **大型バナー（カスタム塗り足し・トンボなし）**：
  ```text
  /raster-to-print 元画像: @rollup_banner.png, 塗り足し: 10mm, トンボ: なし
  ```
- **欧州印刷規格（`Coated FOGRA39`）**：
  ```text
  /raster-to-print 元画像: @poster_highres.png, ICC: CoatedFOGRA39
  ```

---

## 技術アーキテクチャと実戦での課題解決

```mermaid
flowchart TD
    classDef inputStyle fill:#2D3748,stroke:#4A5568,stroke-width:2px,color:#fff;
    classDef stage1Style fill:#2B6CB0,stroke:#2C5282,stroke-width:2px,color:#fff;
    classDef stage2Style fill:#319795,stroke:#285E61,stroke-width:2px,color:#fff;
    classDef stage3Style fill:#4C51BF,stroke:#3C366B,stroke-width:2px,color:#fff;
    classDef stage4Style fill:#6B46C1,stroke:#553C9A,stroke-width:2px,color:#fff;
    classDef outputStyle fill:#276749,stroke:#1C4532,stroke-width:2px,color:#fff;

    subgraph Inputs["入力画像"]
        IN["高解像度ポスター / AI 生成画像<br/>(PNG / JPG)"]:::inputStyle
    end

    subgraph S1["Stage 1: 解像度確認・QRデコード・2D タイル分割 (inspect_image.py)"]
        INS["サイズ確認・OpenCV QR デコード・適応型 2D タイル分割<br/>(余白溝に沿って 1536 px 単位で分割：縦長/横長/大判正方形対応)"]:::stage1Style
    end

    subgraph S2["Stage 2: Trace-First 前景・QR ベクター化 (trace_region.py)"]
        LOGO["ロゴ・アイコン・見出し・鮮明な本文 (stroke >= 2.8px)<br/>(グラデ除去 + 2x/4x 超解像 + VTracer + 忠実度検証)"]:::stage2Style
        QR["QR コードモジュール<br/>(90度シャープポリゴン)"]:::stage2Style
    end

    subgraph S3["Stage 3: レイヤー構築・一括仕上げ検証 (finalize_svg.py)"]
        LAY["レイヤー分けベクター再構築<br/>(300 DPI mm 寸法 + グラデーション)"]:::stage3Style
        FIN["一括実行：衝突検査 + アウトライン化 + 3mm 塗り足し + 2段階視覚差分検証<br/>(FontTools + resvg-py)"]:::stage3Style
        LAY --> FIN
    end

    subgraph S4["Stage 4: CMYK PDF/X-1a 出力・プリフライト (export_cmyk_pdf.py)"]
        CMYK["Ghostscript PDF/X-1a + pikepdf プリフライト<br/>(PDF 1.3 + DeviceCMYK + 100% K + TrimBox/BleedBox)"]:::stage4Style
    end

    subgraph Deliverables["最終印刷成果物"]
        OUT_SVG["Illustrator 編集用 SVG<br/>(<name>_print_bleed.svg)"]:::outputStyle
        OUT_PDF["入稿用 CMYK PDF/X-1a<br/>(<name>_print_cmyk.pdf)"]:::outputStyle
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

### 直面した課題と解決策

1. **縦長ポスターや大判画像はそのままでは細部が潰れ、単純分割では文字が切れる**
   - *解決策*：`<= 1800 px` の小型バナーは分割せず `1×1` を維持し、大判画像は裁ち落とし前の仕上がり寸法と `1.25×` 短辺保護で `1536 px` 単位の 2D グリッドを計算します。`±12%` の範囲で余白溝エネルギーを検証し（明確な余白がない場合は短辺分割を回避）、`8%` オーバーラップ付きで分割します。
2. **フォント置換によるブランド崩れと、グラデーション直接トレースのバンディング問題**
   - *解決策*：**光学 3 層・Trace-First 戦略**を採用。滑らかな背景・グラデーションはネイティブ SVG として保持（3 mm 塗り足し対応・階調段差ゼロ）し、ロゴ・アイコン・見出し・鮮明なテキスト（`stroke >= 2.8 px`）はすべて `trace_region.py` で直接トレースします。平面グラデ除去、50% 閾値、自動 `2×`/`4×` スーパーサンプリング、線幅検査（`< 2.8 px` で警告）、`resvg-py` 忠実度検証（`IoU`・面積比・色差）と自動補正を実施。QR は 90° シャープポリゴンで保持します。
3. **極小文字・AI 滲み文字のフォールバック（多言語 CJK とブランドフォント対応）**
   - *解決策*：`stroke < 2.8 px` や滲んだ極小文字のみ `outline_svg_text.py`（`fonttools` + `uharfbuzz`）へフォールバック。`--font-dir` によるブランドフォント優先、Sans／Serif（`Noto Sans/Serif CJK` 自動キャッシュ）、4 ウェイト（`300`/`400`/`500`/`700`）、`textLength` 行幅補正に対応し、記号フォント除外と実文字 `cmap` カバー率（`>= 90%`）を検証します。
4. **トレース範囲の干渉による二重描画や全体レイアウトずれの見落とし**
   - *解決策*：`finalize_svg.py` がトレース領域と `<text>` の重なりをピクセル単位で検出し、`--source-image` 指定時には 2 段階視覚差分検証（Tier 1: ロゴ／QR 厳密比較、Tier 2: ページ全体構造比較＋3 パネル赤色差分ヒートマップ `<stem>_diff.png`）と 2D タイル／QR 検証を通過してから PDF 出力へ進みます。
5. **SVG には CMYK がなく、黒文字の 4 色掛け合わせや Linux Ghostscript の権限エラー・地域誤判定が起きる**
   - *解決策*：Debian `colord` ICC プロファイル検出と Ghostscript 10.08+ 向け `--permit-file-read` に対応し、PDF/X-1a（PDF 1.3）へ変換してリッチブラックを純黒 `100% K` へ正規化します。`pikepdf` で `TrimBox`/`BleedBox` と不足時の `/GTS_PDFX` `/OutputIntents` を埋め込み、Java 不要のプリフライトを実施。地域自動判定はタイムゾーンより OS ロケールを優先します。
6. **Chrome がないサーバー環境と写真コンテンツへの対応**
   - *解決策*：プレビューは `resvg-py`、PDF は `cairosvg` フォールバックに対応。全面写真は即時ブロックし、部分写真を含む場合はトレースせずユーザーへ確認します。

---

## 前提条件とライセンス

- **[uv](https://docs.astral.sh/uv/)**（依存パッケージを自動取得・Rust 不要）
- **Google Chrome / Chromium** *（任意：不在時は `cairosvg` / `resvg-py` を使用）*
- **Ghostscript + ICC Profiles** *（CMYK PDF/X-1a 出力時のみ）*：`sudo apt-get install -y ghostscript icc-profiles`（Linux）または `brew install ghostscript`（macOS）

[MIT License](LICENSE)
