# Raster to Print (`raster-to-print`)

> 高解像度ラスター画像のポスター・チラシ・インフォグラフィック（`PNG` / `JPG`）を、Adobe Illustrator で編集可能な 100% アウトライン済みベクター SVG と商業印刷対応 CMYK PDF/X-1a へ自動変換します。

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
      <img src="assets/overview.png" alt="PNG ラスター画像からアウトライン済みベクター SVG・CMYK 印刷データへの変換比較" />
      <br />
      <sub><b>出力概要</b>：純ベクターパス、3 mm 塗り足し、コーナートンボ、CMYK</sub>
    </td>
    <td align="center" width="50%">
      <img src="assets/before-after.png" alt="拡大 Before / After 比較：文字アウトライン、マルチカラーロゴ、QR コード" />
      <br />
      <sub><b>拡大比較</b>：シャープな文字、白フチのないロゴ、90° 鮮明な QR コード</sub>
    </td>
  </tr>
</table>

---

## なぜ `raster-to-print` が必要か？

画像生成 AI や元データ（`.ai` / `.psd`）を紛失した場合、手元にはフラットなラスター画像（`PNG` / `JPG`）しか残りません。そのまま商業印刷へ入稿したり一般的な自動トレースにかけると、次のトラブルが発生しがちです。

| そのまま入稿／一般トレースの潜在リスク | `raster-to-print` での解決策 |
| :--- | :--- |
| **フォント欠落でレイアウト崩れ、または小文字が潰れる** | Trace-First 戦略を採用（見出しや `>= 2.8 px` の鮮明な文字は直接トレースして元の字形を保持）。極小文字のみ多言語 CJK／`--font-dir` ブランドフォントへフォールバックし、**100% アウトライン化**（`<text>` 要素ゼロ） |
| **企業ロゴの比率が歪む、隣り合う色の間に白い隙間が出る** | 自動背景除去（単色／グラデーション）＋`2×/4×` スーパーサンプリング＋`vtracer` スタック曲線で隙間を解消し、`resvg-py` で忠実度を自動検証 |
| **QR コードの角が丸まり、印刷後に読み取れない** | 独立して **90° シャープな矩形ポリゴン** で再構築し、出力前に OpenCV で読み取り検証を自動実行 |
| **塗り足し不足で断裁後に白フチが出る・実寸とトンボが欠落** | 300 DPI の物理 `mm` 寸法を設定し、上下左右の塗り足し（デフォルト `3 mm`）と独立レイヤーのコーナートンボを自動付与 |
| **RGB 入稿で差し戻し、黒文字が 4 色掛け合わせで滲む** | `DeviceCMYK` の **PDF/X-1a**（アジア `JapanColor`／欧州 `FOGRA39`／北米 `GRACoL` 対応）を出力し、黒文字・QR を単色 **純黒 `100% K`** へ正規化して `pikepdf` プリフライトを実施 |
| **二重描画・ズレの見落とし、全面写真を無理にベクター化して破綻** | アウトライン前にトレース領域と文字の重なりを検出し、2 段階の視覚差分ヒートマップで検証。全面写真・絵画・3D は**ダイレクトラスタープリプレス**へ自動切替し、部分写真には絶対に自動トレースを実行しません |

**Linux** と **macOS** の両環境で、1 コマンドから 2 種類の入稿グレード成果物を生成します。
1. **`<name>_print_bleed.svg`**：Adobe Illustrator で微調整できる 100% アウトライン済み純ベクター SVG。
2. **`<name>_print_cmyk.pdf`**：そのまま印刷所へ入稿できる商業印刷規格 CMYK PDF/X-1a。

---

## クイックスタート

### 1. Antigravity Plugin のインストール

```bash
agy plugin install https://github.com/sylphlin/raster-to-print
```

> [!NOTE]
> **前提環境**：Python 3.10+ と [uv](https://docs.astral.sh/uv/)（必要な Python パッケージを自動ロードするため、手動の `pip install` や Rust は不要）。CMYK PDF/X-1a 出力時のみ Ghostscript と ICC プロファイルが必要です。
> - **macOS**：`brew install ghostscript`
> - **Linux (Debian/Ubuntu)**：`sudo apt-get install -y ghostscript icc-profiles`
> - **ブラウザ（任意）**：Chrome / Chromium 不在時は `resvg-py`（プレビュー）と `cairosvg`（PDF）へ自動フォールバックします。

### 2. Antigravity で実行

> [!IMPORTANT]
> **画像は必ず `@ファイル`（例：`@poster_highres.png`）またはローカルファイルパスで指定してください。** チャット欄へ直接画像をドラッグ＆ドロップ／貼り付けすると自動圧縮され、小さな文字や QR コードが読み取れなくなります。

```text
/raster-to-print @poster_highres.png
```

### カスタマイズ可能な設定

| 項目 | デフォルト値 | 対応オプション |
| :--- | :--- | :--- |
| **出力形式** | `SVG + PDF` | `SVG + PDF`、`SVG`、`PDF` |
| **塗り足し（Bleed）** | 上下左右 `3 mm` | 任意の mm 値（`0mm`、`3mm`、`5mm`、`10mm` 等） |
| **コーナートンボ** | `on`（`layer-crop-marks` レイヤー、塗り足し外側） | `on`、`off` |
| **地域 / ICC 規格** | `auto`（ロケール優先：アジア `JapanColor`、欧州 `FOGRA39`、北米 `GRACoL`） | `auto`、`asia`、`eu`、`na`、または `.icc` パス指定 |

### 利用シナリオ

- **ワンライン高速変換（すべてデフォルト）**：
  ```text
  /raster-to-print @poster_highres.png
  ```
- **アジア印刷規格（`JapanColor`）を明示指定**：
  ```text
  /raster-to-print 元画像: @poster_highres.png, 地域: asia, 塗り足し: 3mm, 出力: SVG + PDF
  ```
- **印刷用 SVG のみ出力（Illustrator 編集用）**：
  ```text
  /raster-to-print 元画像: @poster_highres.png, 出力: SVG
  ```
- **大型ロールアップバナー（10 mm 塗り足し・トンボなし）**：
  ```text
  /raster-to-print 元画像: @rollup_banner.png, 地域: asia, 塗り足し: 10mm, トンボ: なし
  ```
- **欧州印刷規格（`Coated FOGRA39`）**：
  ```text
  /raster-to-print 元画像: @poster_highres.png, ICC: CoatedFOGRA39
  ```

> [!TIP]
> OS の言語設定が英語（`en_US`）でも日本・台湾・アジアの印刷所へ入稿する場合は、`地域: asia` または `ICC: JapanColor` を明示指定してアジア規格へ固定することをおすすめします。

---

## 対応素材とガードルール

| 素材タイプ | 対応状況 | 動作仕様 |
| :--- | :--- | :--- |
| AI 生成ポスター、チラシ、インフォグラフィック、1 ページ資料、縦長バナー（例：`2:5`） | ✅ 最適 | Trace-First ベクター化・塗り足し／トンボ付与・CMYK PDF/X-1a 出力をフル実行 |
| `.ai` / `.psd` 元データを紛失した高解像度完成画像 | ✅ 対応 | レイヤー分けされた編集用 SVG と入稿用 PDF を再構築 |
| 人物写真や商品写真を一部含む混合レイアウト | ✅ ハイブリッド | 写真領域は高解像度ラスター層のまま保持（自動トレース禁止）し、ロゴ・文字・QR のみ純ベクター化 |
| 全面実写写真、水彩／油絵／粒状タッチのイラスト、フォトリアル 3D レンダリング | ✅ ラスター直出力 | ベクター化せず `export_cmyk_pdf.py` へ自動切替し、`3 mm` ミラー塗り足し・`100% K` トンボ付き **CMYK PDF/X-1a**（任意で 300 DPI CMYK TIFF、300/150 DPI 推奨最大サイズ算出）を出力 |
| 低解像度画像またはチャット圧縮されたサムネイル | ❌ 自動ブロック | 処理を停止し、`@ファイル` または高解像度ローカルパスの指定を案内 |

*(補足：極細文字 `stroke < 2.8 px` や元画像が滲んでいる文字はフォントアウトラインへ自動フォールバックします。特殊な商用フォントを使っている場合は `--font-dir` でフォントディレクトリを指定するか、出力された SVG を Illustrator で微調整してください。)*

---

## 処理フロー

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
        CMYK["Ghostscript PDF/X-1a + pikepdf プリフライト / CMYK TIFF<br/>(ベクター SVG・ラスター直出力 3 mm ミラー塗り足し対応)"]:::stage4Style
    end

    subgraph Deliverables["最終印刷成果物"]
        OUT_SVG["Illustrator 編集用 SVG<br/>(<name>_print_bleed.svg)"]:::outputStyle
        OUT_PDF["入稿用 CMYK PDF/X-1a<br/>(<name>_print_cmyk.pdf)"]:::outputStyle
    end

    IN --> INS
    INS --> LOGO
    INS --> QR
    INS -. "写真 / 絵画 / 3D 直出力" .-> CMYK
    LOGO --> LAY
    QR --> LAY
    FIN --> OUT_SVG
    FIN --> CMYK
    CMYK --> OUT_PDF
```

---

## プロジェクト構成

```text
raster-to-print/
├── plugin.json                  # Antigravity Plugin マニフェスト
├── assets/
│   ├── logo.svg                 # Plugin ベクターアイコン
│   ├── overview.png             # 出力概要プレビュー画像
│   └── before-after.png         # 拡大 Before / After 比較画像
├── rules/
│   └── AGENTS.md                # クライアント実行ルール定義
├── skills/
│   └── raster-to-print/
│       ├── SKILL.md             # Agent Skill 仕様書
│       └── scripts/
│           ├── inspect_image.py         # 解像度チェック・QR デコード・適応型 2D タイル分割
│           ├── trace_region.py          # Trace-First グラデ除去・線幅検査・VTracer・QR 抽出
│           ├── outline_svg_text.py      # 極小文字フォールバック変換 (--font-dir、4 ウェイト、textLength)
│           ├── finalize_svg.py          # 衝突検査・アウトライン化・塗り足し・2 段階視覚差分・QR 検証
│           └── export_cmyk_pdf.py       # CMYK PDF/X-1a (SVG・ラスター直出力)、CMYK TIFF・プリフライト
├── tests/
│   └── test_raster_to_print.py  # タイル分割・ロゴ忠実度・CJK フォント・CMYK PDF オフライン単体テスト
├── LICENSE
└── README*.md
```

---

## ライセンス

本プロジェクトは [MIT License](LICENSE) のもとで公開されています。
