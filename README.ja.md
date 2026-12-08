# Raster to Print (`raster-to-print`)

[![GitHub license](https://img.shields.io/badge/license-MIT-blue.svg)](https://github.com/sylphlin/raster-to-print/blob/main/LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-brightgreen.svg)](https://www.python.org/)
[![VTracer](https://img.shields.io/badge/VTracer-Spline%20Tracing-orange.svg)](https://github.com/visioncortex/vtracer)
[![FontTools + HarfBuzz](https://img.shields.io/badge/FontTools-Text%20Outlining-purple.svg)](https://github.com/fonttools/fonttools)
[![PDF/X-1a](https://img.shields.io/badge/PDF%2FX--1a-DeviceCMYK-red.svg)](https://www.ghostscript.com/)
[![Platform](https://img.shields.io/badge/platform-Linux%20%7C%20macOS-lightgrey.svg)]()

[English (en)](README.md) | [繁體中文 (zh-TW)](README.zh-TW.md) | [简体中文 (zh-CN)](README.zh-CN.md) | [日本語 (ja)](README.ja.md) | [한국어 (ko)](README.ko.md)

---

## 概要

**Raster to Print (`raster-to-print`)** は、高解像度のラスター画像（ポスター、チラシ、インフォグラフィックの `PNG` / `JPG`）を**印刷用フルベクターデータ**へ変換する Antigravity Agent Skill です。**VTracer** による隙間ゼロのロゴトレース、90度シャープな QR コード保持、**FontTools + HarfBuzz** によるクロスプラットフォームの文字アウトライン化（`<text>` 要素ゼロ）、調整可能な**塗り足し（Bleed）とトンボ（Crop Marks）**、および **Ghostscript + pikepdf** による CMYK PDF/X-1a 出力と自動プリフライトチェックを統合しています。

---

## アーキテクチャと処理フロー

```mermaid
flowchart TD
    classDef inputStyle fill:#2D3748,stroke:#4A5568,stroke-width:2px,color:#fff;
    classDef stage1Style fill:#2B6CB0,stroke:#2C5282,stroke-width:2px,color:#fff;
    classDef stage2Style fill:#319795,stroke:#285E61,stroke-width:2px,color:#fff;
    classDef stage3Style fill:#4C51BF,stroke:#3C366B,stroke-width:2px,color:#fff;
    classDef stage4Style fill:#6B46C1,stroke:#553C9A,stroke-width:2px,color:#fff;
    classDef outputStyle fill:#276749,stroke:#1C4532,stroke-width:2px,color:#fff;

    subgraph Inputs["入力画像"]
        IN["高解像度ポスター / チラシ<br/>(PNG / JPG)"]:::inputStyle
    end

    subgraph S1["Stage 1: 解像度確認・QRデコード・2D タイル分割 (inspect_image.py)"]
        INS["サイズ確認・OpenCV QR デコード・適応型 2D タイル分割<br/>(余白溝に沿って 1536 px 単位で分割：縦長/横長/大判正方形対応)"]:::stage1Style
    end

    subgraph S2["Stage 2: ロゴ・QR ベクター化 (trace_region.py)"]
        LOGO["企業ロゴ・多色アイコン<br/>(VTracer スタックスプライン)"]:::stage2Style
        QR["QR コードモジュール<br/>(90度シャープポリゴン)"]:::stage2Style
    end

    subgraph S3["Stage 3: レイヤー構築・一括仕上げ検証 (finalize_svg.py)"]
        LAY["レイヤー分けベクター再構築<br/>(300 DPI mm 寸法 + グラデーション)"]:::stage3Style
        FIN["一括実行：アウトライン化 + 3mm 塗り足し・トンボ + 視覚/QR 検証<br/>(FontTools + resvg-py)"]:::stage3Style
        LAY --> FIN
    end

    subgraph S4["Stage 4: CMYK PDF/X-1a 出力・プリフライト (export_cmyk_pdf.py)"]
        CMYK["Ghostscript PDF/X-1a + pikepdf プリフライト<br/>(DeviceCMYK + 100% K + TrimBox/BleedBox)"]:::stage4Style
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

1. **高解像度チェック・QR デコード・適応型 2D タイル分割（`inspect_image.py`）**：ピクセル寸法確認と OpenCV QR デコードに加え、Gemini 4 の画像予算（`1,120 tokens`）に合わせて縦長・横長・大判正方形画像を余白溝に沿って自動分割（8% オーバーラップ、各タイル `1536 px`）。
2. **ロゴのフォント近似禁止（`trace_region.py`）**：企業ロゴやパートナー標章をシステムフォントで代用せず、`vtracer` スタックスプラインで隙間なくトレースし、QR コードは 90° シャープなポリゴンで保持します。
3. **一括衝突チェック・アウトライン化・塗り足し・2D 検証ゲート（`finalize_svg.py` + `outline_svg_text.py`）**：トレース領域と `<text>` の重なりを自動検出し、全文字をアウトライン化（最小 Linux 環境では Noto Sans CJK を自動キャッシュ）、`3 mm` 塗り足しとトンボを追加し、`resvg-py` 2D プレビュータイルと QR 検証を通過してから PDF へ進みます。
4. **CMYK PDF/X-1a 出力と自動プリフライト（`export_cmyk_pdf.py`）**：ロケール優先の地域 ICC（`--region auto`）と Ghostscript で PDF 1.3 `DeviceCMYK` へ変換（Chrome 不在時は `cairosvg` フォールバック）、リッチブラックを純黒 `100% K` へ正規化し、`pikepdf` で `OutputIntents`・フォント 0・RGB 0・`/SMask` 0・TAC・極細線を検証します。

---

## インストール

```bash
agy plugin install https://github.com/sylphlin/raster-to-print
```

- **[uv](https://docs.astral.sh/uv/)**：依存パッケージを自動取得します（Rust コンパイラ不要）。
- **Google Chrome / Chromium** *（任意：ブラウザがない場合は `cairosvg` で PDF 生成、`resvg-py` で PNG プレビューを実行）*。
- **Ghostscript + ICC Profiles** *（CMYK PDF/X-1a 出力時のみ）*：`sudo apt-get install -y ghostscript icc-profiles`（Linux）または `brew install ghostscript`（macOS）。

---

## Antigravity での使用例（プロンプト）

> [!IMPORTANT]
> **画像は必ず `@ファイル`（例：`@poster_highres.png`）またはローカルファイルパスで指定してください。** チャット欄へ直接画像をドラッグ＆ドロップ／貼り付けすると、自動的に低解像度へ圧縮され、小さな文字や QR コードが読み取れなくなります。

文字のアウトライン化、`vtracer` ロゴ／QR トレース、`3 mm` 塗り足し、トンボ、ロケール優先の地域別 CMYK PDF/X-1a（`--region auto`）は**すべてデフォルトで有効**です。変更したい項目のみ指定してください。

### デフォルト設定一覧

`/raster-to-print @poster_highres.png` を実行すると、文字アウトライン化、ロゴ/QR トレース、写真ガード、`TrimBox`/`BleedBox` 設定および PDF 1.3 プリフライト検査が自動で行われます。変更可能なオプションは以下のとおりです：

| 項目 | デフォルト値 | 対応オプション |
| :--- | :--- | :--- |
| **出力形式** | `SVG + PDF`（アウトライン SVG + CMYK PDF/X-1a） | `SVG + PDF`、`SVG`、`PDF` |
| **塗り足し（Bleed）** | 上下左右 **`3 mm`** | 任意の mm 値（`0mm`、`3mm`、`5mm`、`10mm` 等） |
| **コーナートンボ** | `on`（`layer-crop-marks` レイヤー） | `on`、`off` |
| **地域 / ICC 規格** | `auto`（ロケール優先：アジア `JapanColor`、欧州 `FOGRA39`、北米 `GRACoL`） | `auto`、`asia`、`eu`、`na`、または `.icc` パス指定 |

### シナリオ 1：ワンライン高速変換（すべてデフォルト）

```text
/raster-to-print @poster_highres.png
```

### シナリオ 2：出力パラメータを明示指定

```text
/raster-to-print 元画像: @poster_highres.png, 塗り足し: 3mm, 出力: SVG + PDF
```

### シナリオ 3：印刷用 SVG のみ出力（Illustrator 編集用）

```text
/raster-to-print 元画像: @poster_highres.png, 出力: SVG
```

### シナリオ 4：大型バナー（カスタム塗り足し・トンボなし）

```text
/raster-to-print 元画像: @rollup_banner.png, 塗り足し: 10mm, トンボ: なし
```

### シナリオ 5：欧州印刷規格（`Coated FOGRA39`）

```text
/raster-to-print 元画像: @poster_highres.png, ICC: CoatedFOGRA39
```

---

## ライセンス

[MIT License](LICENSE)
