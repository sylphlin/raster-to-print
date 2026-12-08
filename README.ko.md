# Raster to Print (`raster-to-print`)

[![GitHub license](https://img.shields.io/badge/license-MIT-blue.svg)](https://github.com/sylphlin/raster-to-print/blob/main/LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-brightgreen.svg)](https://www.python.org/)
[![VTracer](https://img.shields.io/badge/VTracer-Spline%20Tracing-orange.svg)](https://github.com/visioncortex/vtracer)
[![FontTools + HarfBuzz](https://img.shields.io/badge/FontTools-Text%20Outlining-purple.svg)](https://github.com/fonttools/fonttools)
[![PDF/X-1a](https://img.shields.io/badge/PDF%2FX--1a-DeviceCMYK-red.svg)](https://www.ghostscript.com/)
[![Platform](https://img.shields.io/badge/platform-Linux%20%7C%20macOS-lightgrey.svg)]()

[English (en)](README.md) | [繁體中文 (zh-TW)](README.zh-TW.md) | [简体中文 (zh-CN)](README.zh-CN.md) | [日本語 (ja)](README.ja.md) | [한국어 (ko)](README.ko.md)

---

## 개요

**Raster to Print (`raster-to-print`)** 는 고해상도 래스터 포스터, 전단지, 인포그래픽(`PNG` / `JPG`)을 **인쇄용 순수 벡터 파일**로 변환하는 Antigravity Agent Skill입니다. **VTracer** 기반 이음새 없는 로고 트레이싱, 선명한 QR 코드 보존, **FontTools + HarfBuzz** 크로스 플랫폼 텍스트 아웃라인(윤곽선) 변환, 사용자 지정 가능한 **도련(Bleed) 및 재단선(Crop Marks)**, 그리고 **Ghostscript + pikepdf** CMYK PDF/X-1a 변환 및 자동 프리플라이트 검사를 통합 제공합니다.

---

## 파이프라인 아키텍처

```mermaid
flowchart TD
    classDef inputStyle fill:#2D3748,stroke:#4A5568,stroke-width:2px,color:#fff;
    classDef stage1Style fill:#2B6CB0,stroke:#2C5282,stroke-width:2px,color:#fff;
    classDef stage2Style fill:#319795,stroke:#285E61,stroke-width:2px,color:#fff;
    classDef stage3Style fill:#4C51BF,stroke:#3C366B,stroke-width:2px,color:#fff;
    classDef stage4Style fill:#6B46C1,stroke:#553C9A,stroke-width:2px,color:#fff;
    classDef outputStyle fill:#276749,stroke:#1C4532,stroke-width:2px,color:#fff;

    subgraph Inputs["입력 이미지"]
        IN["고해상도 포스터 / 전단지<br/>(PNG / JPG)"]:::inputStyle
    end

    subgraph S1["Stage 1: 해상도 검증, QR 디코딩 및 2D 타일 분할 (inspect_image.py)"]
        INS["크기 확인, OpenCV QR 디코딩 및 적응형 2D 타일 분할<br/>(여백 기준 1536 px 분할: 세로/가로/대형 정사각형 지원)"]:::stage1Style
    end

    subgraph S2["Stage 2: 로고 및 QR 벡터화 (trace_region.py)"]
        LOGO["기업 로고 및 다색 아이콘<br/>(VTracer 스택 스플라인)"]:::stage2Style
        QR["QR 코드 모듈<br/>(90도 직각 폴리곤)"]:::stage2Style
    end

    subgraph S3["Stage 3: 레이어 재구성 및 원패스 마무리 검증 (finalize_svg.py)"]
        LAY["레이어 기반 벡터 재구성<br/>(300 DPI mm 규격 + 그라데이션)"]:::stage3Style
        FIN["원패스 아웃라인 + 3mm 도련/재단선 + 시각/QR 검증<br/>(FontTools + resvg-py)"]:::stage3Style
        LAY --> FIN
    end

    subgraph S4["Stage 4: CMYK PDF/X-1a 내보내기 및 프리플라이트 (export_cmyk_pdf.py)"]
        CMYK["Ghostscript PDF/X-1a + pikepdf 프리플라이트<br/>(DeviceCMYK + 100% K + TrimBox/BleedBox)"]:::stage4Style
    end

    subgraph Deliverables["최종 인쇄 산출물"]
        OUT_SVG["Illustrator 편집용 SVG<br/>(<name>_print_bleed.svg)"]:::outputStyle
        OUT_PDF["인쇄소 전달용 CMYK PDF/X-1a<br/>(<name>_print_cmyk.pdf)"]:::outputStyle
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

1. **고해상도 검증, QR 디코딩 및 적응형 2D 타일 분할 (`inspect_image.py`)**: 픽셀 크기 확인 및 OpenCV QR 디코딩과 함께, Gemini 4 이미지 예산(`1,120 tokens`)에 맞춰 세로형(`1×N`), 가로형(`M×1`), 대형 정사각형(`N×N`) 이미지를 여백 기준으로 자동 분할합니다(8% 오버랩, 타일당 `1536 px`).
2. **로고 폰트 대체 금지 원칙 (`trace_region.py`)**: 기업 로고나 파트너 마크를 시스템 폰트로 대체하지 않고 `vtracer` 스택 스플라인으로 빈틈없이 트레이싱하며, QR 코드는 90° 직각 폴리곤으로 유지합니다.
3. **원패스 겹침 검사, 아웃라인, 도련 및 2D 검증 게이트 (`finalize_svg.py` + `outline_svg_text.py`)**: 트레이싱 영역과 `<text>` 겹침을 자동 감지하고, 모든 텍스트를 아웃라인 변환(최소 Linux에서는 Noto Sans CJK 자동 캐시), `3 mm` 도련 및 재단선 추가 후 `resvg-py` 2D 타일 미리보기와 QR 검증을 통과해야 PDF로 진행합니다.
4. **CMYK PDF/X-1a 내보내기 및 자동 프리플라이트 (`export_cmyk_pdf.py`)**: 로케일 우선 지역 ICC(`--region auto`)와 Ghostscript로 PDF 1.3 `DeviceCMYK` 변환(Chrome 미설치 시 `cairosvg` 폴백), 4도 검정을 순흑 `100% K`로 정규화하며, `pikepdf`로 `OutputIntents`, 폰트 0, RGB 0, `/SMask` 0, TAC 및 세선 여부를 검증합니다.

---

## 설치 방법

```bash
agy plugin install https://github.com/sylphlin/raster-to-print
```

- **[uv](https://docs.astral.sh/uv/)**: 필요한 Python 패키지를 자동으로 불러옵니다(Rust 설치 불필요).
- **Google Chrome / Chromium** *(선택 사항: 브라우저가 없으면 `cairosvg`로 PDF 생성, `resvg-py`로 PNG 미리보기를 실행)*.
- **Ghostscript + ICC Profiles** *(CMYK PDF/X-1a 내보내기 시 필요)*: `sudo apt-get install -y ghostscript icc-profiles` (Linux) 또는 `brew install ghostscript` (macOS).

---

## Antigravity 사용 예시 (프롬프트)

> [!IMPORTANT]
> **이미지는 반드시 `@파일`(예: `@poster_highres.png`) 또는 로컬 파일 경로로 지정해 주세요.** 채팅창에 이미지를 직접 드래그/붙여넣기하면 플랫폼이 자동으로 저해상도로 압축하여 작은 글자와 QR 코드가 흐려집니다.

텍스트 아웃라인, `vtracer` 로고/QR 트레이싱, `3 mm` 도련, 재단선, 로케일 우선 지역 CMYK PDF/X-1a(`--region auto`)는 **모두 기본 활성화**되어 있으므로 변경할 옵션만 지정하면 됩니다.

### 기본 설정 요약

`/raster-to-print @poster_highres.png` 실행 시 텍스트 아웃라인, 로고/QR 트레이싱, 사진 보호, `TrimBox`/`BleedBox` 기록 및 PDF 1.3 프리플라이트 검사가 자동 수행됩니다. 아래 설정은 프롬프트에서 변경할 수 있습니다:

| 항목 | 기본값 | 지원 옵션 |
| :--- | :--- | :--- |
| **출력 형식** | `SVG + PDF` (아웃라인 도련 SVG + CMYK PDF/X-1a) | `SVG + PDF`, `SVG`, `PDF` |
| **도련 (Bleed)** | 상하좌우 **`3 mm`** | 임의의 mm 값 (`0mm`, `3mm`, `5mm`, `10mm` 등) |
| **코너 재단선** | `on` (`layer-crop-marks` 레이어) | `on`, `off` |
| **지역 / ICC 표준** | `auto` (로케일 우선: 아시아 `JapanColor`, 유럽 `FOGRA39`, 북미 `GRACoL`) | `auto`, `asia`, `eu`, `na` 또는 사용자 지정 `.icc` 경로 |

### 시나리오 1: 한 줄 빠른 변환 (전체 기본값 적용)

```text
/raster-to-print @poster_highres.png
```

### 시나리오 2: 출력 옵션 명시 지정

```text
/raster-to-print 원본: @poster_highres.png, 도련: 3mm, 출력: SVG + PDF
```

### 시나리오 3: 인쇄용 SVG만 내보내기 (Illustrator 편집용)

```text
/raster-to-print 원본: @poster_highres.png, 출력: SVG
```

### 시나리오 4: 대형 배너 (사용자 지정 도련, 재단선 제외)

```text
/raster-to-print 원본: @rollup_banner.png, 도련: 10mm, 재단선: 끄기
```

### 시나리오 5: 유럽 인쇄 표준 (`Coated FOGRA39`)

```text
/raster-to-print 원본: @poster_highres.png, ICC: CoatedFOGRA39
```

---

## 라이선스

[MIT License](LICENSE)
