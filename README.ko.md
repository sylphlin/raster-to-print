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

    subgraph S1["Stage 1: 해상도 검증 및 QR 디코딩 (inspect_image.py)"]
        INS["픽셀 크기 확인 및 영역 크롭<br/>(가독성 확인 + OpenCV QR 디코딩)"]:::stage1Style
    end

    subgraph S2["Stage 2: 로고 및 QR 벡터화 (trace_region.py)"]
        LOGO["기업 로고 및 다색 아이콘<br/>(VTracer 스택 스플라인)"]:::stage2Style
        QR["QR 코드 모듈<br/>(90도 직각 폴리곤)"]:::stage2Style
    end

    subgraph S3["Stage 3: 레이어 재구성 및 텍스트 아웃라인 (outline_svg_text.py)"]
        LAY["레이어 기반 벡터 재구성<br/>(300 DPI mm 규격 + 그라데이션)"]:::stage3Style
        OUTL["크로스 플랫폼 텍스트 아웃라인<br/>(FontTools + HarfBuzz)"]:::stage3Style
        LAY --> OUTL
    end

    subgraph S4["Stage 4: 도련 및 CMYK PDF/X-1a (prepare_bleed_svg.py / export_cmyk_pdf.py)"]
        BLEED["도련 확장 및 코너 재단선<br/>(기본 3 mm 도련 + 재단선)"]:::stage4Style
        CMYK["Ghostscript PDF/X-1a + pikepdf 프리플라이트<br/>(DeviceCMYK + TrimBox/BleedBox)"]:::stage4Style
        BLEED --> CMYK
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
    OUTL --> BLEED
    BLEED --> OUT_SVG
    CMYK --> OUT_PDF
```

---

## 설치 방법

```bash
agy plugin install https://github.com/sylphlin/raster-to-print
```

- **[uv](https://docs.astral.sh/uv/)**: 필요한 Python 패키지를 자동으로 불러옵니다(Rust 설치 불필요).
- **Google Chrome / Chromium** *(선택 사항: 브라우저가 없으면 `cairosvg`로 PDF 생성, `resvg-py`로 PNG 미리보기를 실행)*。
- **Ghostscript + ICC Profiles** *(CMYK PDF/X-1a 내보내기 시 필요)*: `sudo apt-get install -y ghostscript icc-profiles` (Linux) 또는 `brew install ghostscript` (macOS).

---

## Antigravity 사용 예시 (프롬프트)

> [!IMPORTANT]
> **이미지는 반드시 `@파일`(예: `@poster_highres.png`) 또는 로컬 파일 경로로 지정해 주세요.** 채팅창에 이미지를 직접 드래그/붙여넣기하면 플랫폼이 자동으로 저해상도로 압축하여 작은 글자와 QR 코드가 흐려집니다.

텍스트 아웃라인, 로고/QR 트레이싱, 3 mm 도련, 재단선, CMYK PDF/X-1a(Japan Color 2001 Coated)는 **모두 기본 활성화**되어 있으므로 변경할 옵션만 지정하면 됩니다.

### 기본 설정 요약

`/raster-to-print @poster_highres.png` 실행 시 아래 기본값이 자동 적용됩니다:

| 항목 | 기본값 | 지원 옵션 |
| :--- | :--- | :--- |
| **출력 형식** | `SVG + PDF` (아웃라인 도련 SVG + CMYK PDF/X-1a) | `SVG + PDF`, `SVG`, `PDF` |
| **텍스트 아웃라인** | 활성화 (남은 `<text>` 태그 `0`개) | 항상 활성화 |
| **로고 / QR 트레이싱** | 로고는 `vtracer` 스플라인, QR은 90° 직각 폴리곤 | 항상 활성화 (예외 시 `--force-trace`) |
| **사진 콘텐츠 보호** | 전체 사진은 즉시 차단; 부분 사진은 벡터화하지 않고 고해상도 임베드 여부 확인 | 자동 감지 + 사용자 확인 |
| **도련 (Bleed)** | 상하좌우 **`3 mm`** | 임의의 mm 값 (`0mm`, `3mm`, `5mm`, `10mm` 등) |
| **코너 재단선** | 활성화 (`layer-crop-marks` 레이어) | `on`, `off` |
| **지역 / ICC 표준** | `auto` (로케일 우선: 아시아 `JapanColor`, 유럽 `FOGRA39`, 북미 `GRACoL`) | `auto`, `asia`, `eu`, `na` 또는 사용자 지정 `.icc` 경로 |
| **PDF 페이지 박스** | `TrimBox` 및 `BleedBox` 자동 기록 | 항상 활성화 |
| **프리플라이트 검사** | 활성화 (PDF 1.3, `OutputIntents`, 폰트 0, RGB 0, `/SMask` 0, `100% K`, TAC 및 세선 검사) | 항상 활성화 |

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
