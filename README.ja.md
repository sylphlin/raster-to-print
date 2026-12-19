# Raster to Print (`raster-to-print`)

> 高解像度ラスター画像のポスター・チラシ・インフォグラフィック（`PNG` / `JPG`）を、Adobe Illustrator で編集可能な 100% アウトライン済みベクター SVG と商業印刷対応 CMYK PDF/X-1a へ自動変換します。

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
| **ロゴが歪む・内部の白ハイライトが抜ける・色境界に白フチが出る** | 境界 Flood-Fill とグラデーション背景除去（内部の白目や淡いクリーム色を保持）＋`2×/4×` スーパーサンプリング＋`vtracer` スタック曲線で解消し、`resvg-py` で忠実度を自動検証 |
| **QR コードの角が丸まる・中央ブランドロゴが消える・印刷後に読み取れない** | 通常・ロゴ入り QR コードともに **90° シャープな矩形ポリゴン**でトレース（`--sharp` で中央ロゴと色味を保持）し、`zxing-cpp`（OpenCV フォールバック）で元画像との完全一致を自動検証 |
| **塗り足し不足・大判比率崩れ・ステッカー用カットライン欠落** | 物理 `mm` 寸法（`--fit contain|cover`、視距離 DPI、`5080 mm` 超の自動縮尺に対応）、塗り足し（既定 `3 mm`）、コーナートンボ、任意の純ベクター `--die-cut-mm` カットラインを自動付与 |
| **RGB 差し戻し・PDF 画像劣化・黒文字の 4 色掛け合わせ滲み** | 可逆 `FlateEncode` の `DeviceCMYK` **PDF/X-1a**（アジア `JapanColor`／欧州 `FOGRA39`／北米 `GRACoL`、Ghostscript `default_cmyk.icc` 備援）を出力し、黒文字・QR を **純黒 `100% K`** へ正規化して `pikepdf` プリフライトを実施 |
| **CIS ロゴの微細な崩れ・マスコットの目や線のズレ・文字欠落・PDF 変換破綻** | `verify_print.py` が SVG と**最終 CMYK PDF の TrimBox 実レンダリング**を原画照合（原解像度 CIS 検証、細グリッド最悪パッチ SSIM/Edge F1、P95 境界ズレ、ブランド色保持、欠落検出、200–300% `_audit_sheet.png`） |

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
> - **Windows**：**WSL2** 経由で実行してください（上記の Linux 手順を参照）。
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
| 全面実写写真、ソフトシェード 2.5D イラスト、水彩／油絵、3D レンダリング | ✅ ラスター直出力 | ベクター化せず、解像度不足時は `upscale_image.py` でローカル API 不要の超解像（`ncnn` / `onnxruntime` Real-ESRGAN、オフライン時は Lanczos）を実行し、`export_cmyk_pdf.py` で可逆 **CMYK PDF/X-1a**（単色／ミラー塗り足し、`--fit`、`--die-cut-mm` カットライン、`5080 mm` 超自動縮尺、任意 CMYK TIFF）を出力 |
| 低解像度画像またはチャット圧縮されたサムネイル | ❌ 自動ブロック | 処理を停止し、`@ファイル` または高解像度ローカルパスの指定を案内 |

*(補足：極細文字 `stroke < 2.8 px` や元画像が滲んでいる文字はフォントアウトラインへ自動フォールバックします。特殊な商用フォントを使っている場合は `--font-dir` でフォントディレクトリを指定するか、出力された SVG を Illustrator で微調整してください。)*

---

## Gemini Nano Banana 3 のネイティブ SVG 生成との違い

### 使い分けの目安

- **Gemini Nano Banana 3 を選ぶ**：**0→1 のアイデア出し**、新規デザインの生成、Web やプレゼン資料など画面表示向けの軽量ベクター作成。
- **`raster-to-print` を選ぶ**：**すでに完成済みのラスター画像がある**状態で、元の造形とレイアウトを忠実に保った Illustrator 編集用の純ベクターアウトライン SVG や、そのまま入稿できる CMYK PDF/X-1a が必要な場合。

### 主な違い

既存のポスター画像を Nano Banana 3 で直接 SVG 化すると、低解像度ラスターの埋め込みパッチ（非純ベクター）、ロゴの歪みやテキスト置換、書体ズレ、単一ターン出力トークン上限、テキスト未アウトライン化、商業印刷仕様の欠落などが起きやすくなります。

| 比較項目 | Gemini Nano Banana 3（ネイティブ SVG / 8K） | `raster-to-print` |
| :--- | :--- | :--- |
| **主な適用フェーズ** | **0→1 のクリエイティブ生成**：ゼロからの新規デザイン作成、Web・スライド用の軽量ベクター | **既存原稿の印刷入稿化**：既存のラスター画像（AI 生成画像・元データ紛失）を商業印刷レベルのベクター・入稿データへ変換 |
| **ベクター純度（PNG→SVG 変換）** | **ラスター混在パッチ（疑似ベクター）**：既存 PNG を SVG 化する際、アイコン・イラスト・QR コードなどの複雑な領域は元画像を大幅に低解像度化した base64 PNG の `<image>` として埋め込み、`<clipPath>` で切り抜いて貼り戻す（複数回重複埋め込みされてファイルが肥大化することも多い）ため、実質は「ベクター外枠＋低解像度ラスター切り抜き」 | **100% 純ベクターパス**：グラフィック原稿内のロゴ・アイコン・見出し・90° シャープな QR コードをすべて真のベクター `<path>` に変換し、**埋め込みラスター `<image>` ゼロ**を実現（実写写真を含む混合レイアウトのみ意図的に原解像度写真層を保持）。重複パッチのないクリーンな構造 |
| **ロゴと文字の再現度** | **ロゴが歪む・テキスト化される**：単一ターンでパスを再生成するため複雑なロゴは筆画が崩れやすく、ブランドロゴタイプも一般的な `<text>` に置き換わることがある。<br>**書体が一致しにくい**：フォントファイルに依存するため、カスタムフォント対応であっても実務では元デザイナーのフォントが手元にない（または AI 生成文字に対応するフォント自体がない）ことが多く、書体スタイルがズレやすい | **ロゴをピクセル単位でトレース**：Trace-First 戦略により、ブランドロゴやロゴタイプは元画像から直接パスをトレースし再レンダリング検証するため、高い忠実度で形状を維持。<br>**元フォント不要で再現**：鮮明な文字（`>= 2.8 px`）は直接トレースして字形と字間を保持し、極細文字のみフォント再構築へフォールバック |
| **複雑なポスター・大判出力** | **単一ターンのトークン上限に制約**：モデルの出力トークン上限（現在 65k output tokens）により、要素の多い複雑なポスターはすべてを純ベクターで生成できず、途中切断による破損、文字抜け、またはラスターパッチへのフォールバックが起きやすい。<br>**大判印刷の解像度に上限**：変換 SVG 内の低解像度パッチは拡大するとジャギーやモザイクが発生。純ラスター出力も解像度上限（現在 8K、3:4 `7,008 × 9,344 px` 換算）に制約され、300 DPI 精細印刷は約 `59 × 79 cm`（A1 未満）、150 DPI 展示出力は約 `119 × 158 cm`（ほぼ 2A0 相当で、3〜6 m のステージ背板や大型屋外出力には不足） | **単一ターン上限なし**：`trace_region.py --out` が大容量パス断片をディスクへ直接書き出し、エージェントは軽量なスケルトン SVG（`data-include`）のみを編集して `finalize_svg.py` / `assemble_svg.py` でローカル結合（LLM トークン消費ゼロ）。<br>**純ベクターで印刷サイズ上限なし**：全要素が純ベクターパスのため理論上の物理サイズ上限がなく、A0・数メートル級の背板・大型屋外出力まで劣化なく拡大可能 |
| **商業印刷（プリプレス）仕様** | **テキスト未アウトラインで直接入稿不可**：ネイティブ SVG は編集可能な `<text>` とクラウドフォント参照（`@import` Google Fonts など）を残すため、オフラインの Illustrator や印刷所 RIP で文字化け・レイアウト崩れが起きやすい。<br>**物理レイアウト仕様が欠落**：デジタル RGB のみで、物理 `mm` 寸法・塗り足し・トンボを含まない。<br>**CMYK 変換とプリフライト非対応**：地域規格 ICC、純黒 `100% K` 正規化、PDF/X-1a 書き出し、入稿前自動チェックに非対応 | **テキストを 100% アウトライン化**：トレース文字・フォント補完文字ともにすべてベクターパスへ変換（残存 `<text>` 要素ゼロを検証）し、入稿時の文字化けを防止。<br>**物理寸法・塗り足しを標準装備**：300 DPI の物理 `mm` 寸法、塗り足し（既定 `3 mm`）、独立レイヤーの四角トンボを自動付与。<br>**完全な CMYK パッケージとプリフライト**：地域規格（`JapanColor`／`FOGRA39`／`GRACoL`）の CMYK PDF/X-1a を書き出し、黒文字と QR を純黒 `100% K` へ正規化したうえで `pikepdf` による自動プリフライトを実施 |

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

    subgraph S1["Stage 1: 解像度確認・マルチ戦略 QR デコード・2D タイル分割 (inspect_image.py)"]
        INS["サイズ確認・zxing-cpp/OpenCV 多段階 QR デコード + JSON マニフェスト・適応型 2D タイル分割<br/>(余白溝に沿って 1536 px 単位で分割：縦長/横長/大判正方形対応)"]:::stage1Style
    end

    subgraph S2["Stage 2: Trace-First 前景・ロゴ入り QR ベクター化 (trace_region.py)"]
        LOGO["ロゴ・アイコン・見出し・鮮明な本文 (stroke >= 2.8px)<br/>(グラデ除去 + 2x/4x 超解像 + VTracer --out 出力 + 忠実度検証)"]:::stage2Style
        QR["通常・ブランドロゴ入り QR コード<br/>(--sharp 90度ポリゴン + 中央ロゴ保持 -> .svgfrag)"]:::stage2Style
    end

    subgraph S3["Stage 3: 軽量スケルトン SVG・一括結合と仕上げ検証 (assemble_svg.py / finalize_svg.py)"]
        LAY["軽量・編集可能なスケルトン SVG<br/>(300 DPI mm 寸法 + グラデーション + data-include 参照)"]:::stage3Style
        FIN["一括実行：自動結合 + 衝突検査 + アウトライン化 + 3mm 塗り足し + 視覚差分・QR 一致検証<br/>(FontTools + resvg-py + 元画像/プレビュー QR 照合)"]:::stage3Style
        LAY --> FIN
    end

    subgraph S4["Stage 4: ローカル超解像・CMYK PDF/X-1a・最終校正検証 (upscale_image.py / export_cmyk_pdf.py / verify_print.py)"]
        CMYK["ローカル Real-ESRGAN ONNX/ncnn 超解像 + 可逆 PDF/X-1a + TrimBox 実レンダリング検証<br/>(塗り足し・カットライン・5080 mm 超自動縮尺 + CIS/マスコット輪郭ズレ監査シート)"]:::stage4Style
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
├── skills/
│   └── raster-to-print/
│       ├── SKILL.md             # Agent Skill 仕様書
│       └── scripts/
│           ├── inspect_image.py         # 解像度・グラデ判定・視距離 DPI 計算・QR デコード/一致検証・2D 分割
│           ├── trace_region.py          # Flood-Fill/グラデ除去・VTracer・構造認識 QR ベクター再構築 (--mode qr-reconstruct)
│           ├── assemble_svg.py          # ローカル零トークン SVG 断片結合 + ローカル <image> 自動 Data URI 埋込
│           ├── outline_svg_text.py      # 多言語 cmap フォールバック変換 (--cjk-variant、--font-dir、.notdef 検査、-o)
│           ├── finalize_svg.py          # 自動結合・アウトライン・--preset A0..A5 比率拡張・塗り足し・監査シート・QR 検証
│           ├── upscale_image.py         # ローカル API 不要超解像 (ncnn/ONNX Real-ESRGAN・シームレス分割・QR ガード)
│           ├── verify_print.py          # 端対端 CIS/マスコット/PDF TrimBox 検証 (異比率アライン・--ignore-region)
│           └── export_cmyk_pdf.py       # 可逆 CMYK PDF/X-1a (--preset・--fit auto・ベクター保持 Preflight・ICC 警告)
├── tests/
│   └── test_raster_to_print.py  # タイル分割・Flood-Fill・結合・QR・超解像・カットライン・端対端検証テスト
└── README*.md
```
