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

    subgraph S1["Stage 1: 解像度確認・QRデコード (inspect_image.py)"]
        INS["サイズ確認と分割クロップ<br/>(可読性確認 + OpenCV QR デコード)"]:::stage1Style
    end

    subgraph S2["Stage 2: ロゴ・QR ベクター化 (trace_region.py)"]
        LOGO["企業ロゴ・多色アイコン<br/>(VTracer スタックスプライン)"]:::stage2Style
        QR["QR コードモジュール<br/>(90度シャープポリゴン)"]:::stage2Style
    end

    subgraph S3["Stage 3: レイヤー構築・アウトライン化 (outline_svg_text.py)"]
        LAY["レイヤー分けベクター再構築<br/>(300 DPI mm 寸法 + グラデーション)"]:::stage3Style
        OUTL["クロスプラットフォーム文字アウトライン化<br/>(FontTools + HarfBuzz)"]:::stage3Style
        LAY --> OUTL
    end

    subgraph S4["Stage 4: 塗り足し・CMYK PDF/X-1a (prepare_bleed_svg.py / export_cmyk_pdf.py)"]
        BLEED["塗り足し拡張とコーナートンボ<br/>(デフォルト 3 mm + トンボ)"]:::stage4Style
        CMYK["Ghostscript PDF/X-1a + pikepdf プリフライト<br/>(DeviceCMYK + TrimBox/BleedBox)"]:::stage4Style
        BLEED --> CMYK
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
    OUTL --> BLEED
    BLEED --> OUT_SVG
    CMYK --> OUT_PDF
```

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

文字のアウトライン化、ロゴ／QR トレース、3 mm 塗り足し、トンボ、CMYK PDF/X-1a（Japan Color 2001 Coated）は**すべてデフォルトで有効**です。変更したい項目のみ指定してください。

### デフォルト設定一覧

`/raster-to-print @poster_highres.png` を実行すると、以下のデフォルト設定が適用されます：

| 項目 | デフォルト値 | 対応オプション |
| :--- | :--- | :--- |
| **出力形式** | `SVG + PDF`（アウトライン SVG + CMYK PDF/X-1a） | `SVG + PDF`、`SVG`、`PDF` |
| **文字アウトライン** | 有効（残存 `<text>` 要素：`0`） | 常時有効 |
| **ロゴ / QR トレース** | ロゴは `vtracer` スプライン；QR は 90° シャープポリゴン | 常時有効（例外時は `--force-trace`） |
| **写真・連続調ガード** | 全面写真は即時ブロック；部分写真はベクター化せず高解像度埋め込みを確認 | 自動検出 + ユーザー確認 |
| **塗り足し（Bleed）** | 上下左右 **`3 mm`** | 任意の mm 値（`0mm`、`3mm`、`5mm`、`10mm` 等） |
| **コーナートンボ** | 有効（`layer-crop-marks` レイヤー） | `on`、`off` |
| **地域 / ICC 規格** | `auto`（ロケール優先：アジア `JapanColor`、欧州 `FOGRA39`、北米 `GRACoL`） | `auto`、`asia`、`eu`、`na`、または `.icc` パス指定 |
| **PDF ボックス** | `TrimBox` と `BleedBox` を自動設定 | 常時有効 |
| **プリフライト検査** | 有効（PDF 1.3、`OutputIntents`、フォント 0、RGB 0、`/SMask` 0、`100% K`、TAC・極細線検査） | 常時有効 |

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
