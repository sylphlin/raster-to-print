# Raster to Print (`raster-to-print`)

[![GitHub license](https://img.shields.io/badge/license-MIT-blue.svg)](https://github.com/sylphlin/raster-to-print/blob/main/LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-brightgreen.svg)](https://www.python.org/)
[![VTracer](https://img.shields.io/badge/VTracer-Spline%20Tracing-orange.svg)](https://github.com/visioncortex/vtracer)
[![FontTools + HarfBuzz](https://img.shields.io/badge/FontTools-Text%20Outlining-purple.svg)](https://github.com/fonttools/fonttools)
[![PDF/X-1a](https://img.shields.io/badge/PDF%2FX--1a-DeviceCMYK-red.svg)](https://www.ghostscript.com/)
[![Platform](https://img.shields.io/badge/platform-Linux%20%7C%20macOS-lightgrey.svg)]()

[English (en)](README.md) | [繁體中文 (zh-TW)](README.zh-TW.md) | [简体中文 (zh-CN)](README.zh-CN.md) | [日本語 (ja)](README.ja.md) | [한국어 (ko)](README.ko.md)

---

## 왜 이 Skill이 필요한가요?

### 해결하려는 문제

이미지 생성 AI로 포스터, 전단지, 인포그래픽을 몇 초 만에 만들 수 있지만, AI가 출력하는 결과물은 편집 가능한 **원본 벡터 디자인 파일(`.ai` / `.psd`)이 없는 평면 래스터 이미지(`PNG` / `JPG`)**뿐입니다. 이 점이 바로 본 Skill을 만들게 된 핵심 출발점입니다(원본 파일을 분실한 일반 이미지에도 동일하게 적용됩니다). 이를 그대로 상업 인쇄에 맡기면 다음과 같은 문제가 자주 발생합니다.

- **일반 자동 트레이싱의 한계**: 작은 글자가 뭉개지고, 기업 로고의 비율이 깨지며, QR 코드가 인식되지 않습니다.
- **인쇄소 반려 및 인쇄 불량**: 폰트 누락으로 인한 레이아웃 깨짐, 도련 부족으로 인한 흰 테두리, 검은 글자가 4도 검정으로 번져 나오는 문제가 생깁니다.

### `raster-to-print`의 해결 방식

Antigravity에서 고해상도 이미지를 `@파일`로 지정하기만 하면 **Linux와 macOS 모두에서** 바로 사용할 수 있는 **두 가지 인쇄용 파일**을 만들어 줍니다.

1. **Illustrator 편집용 순수 벡터 SVG**(`<name>_print_bleed.svg`): 모든 텍스트가 윤곽선으로 변환되어 폰트 문제가 없고, 로고와 QR 코드를 원본 그대로 재현하며 도련과 재단선까지 포함됩니다.
2. **인쇄소 바로 전달용 CMYK PDF**(`<name>_print_cmyk.pdf`): 지역 인쇄 색상 표준을 자동 적용하고 인쇄 전 품질 검사를 완료합니다.

---

## 빠른 시작

### 1. 설치

```bash
agy plugin install https://github.com/sylphlin/raster-to-print
```

### 2. Antigravity 사용법

> [!IMPORTANT]
> **이미지는 반드시 `@파일`(예: `@poster_highres.png`) 또는 로컬 파일 경로로 지정해 주세요.** 채팅창에 이미지를 직접 드래그/붙여넣기하면 플랫폼이 자동으로 저해상도로 압축하여 작은 글자와 QR 코드가 흐려집니다.

`/raster-to-print @poster_highres.png` 한 줄만 실행하면 텍스트 아웃라인, 로고/QR 트레이싱, 사진 보호, `3 mm` 도련 및 재단선, 시각/QR 검증, CMYK PDF 내보내기까지 자동으로 처리됩니다.

### 변경 가능한 기본 설정

| 항목 | 기본값 | 지원 옵션 |
| :--- | :--- | :--- |
| **출력 형식** | `SVG + PDF` | `SVG + PDF`, `SVG`, `PDF` |
| **도련 (Bleed)** | 상하좌우 **`3 mm`** | 임의의 mm 값 (`0mm`, `3mm`, `5mm`, `10mm` 등) |
| **코너 재단선** | `on` (`layer-crop-marks` 레이어) | `on`, `off` |
| **지역 / ICC 표준** | `auto` (로케일 우선: 아시아 `JapanColor`, 유럽 `FOGRA39`, 북미 `GRACoL`) | `auto`, `asia`, `eu`, `na` 또는 사용자 지정 `.icc` 경로 |

### 주요 시나리오

- **한 줄 빠른 변환 (전체 기본값)**:
  ```text
  /raster-to-print @poster_highres.png
  ```
- **출력 옵션 명시 지정**:
  ```text
  /raster-to-print 원본: @poster_highres.png, 도련: 3mm, 출력: SVG + PDF
  ```
- **인쇄용 SVG만 내보내기 (Illustrator 편집용)**:
  ```text
  /raster-to-print 원본: @poster_highres.png, 출력: SVG
  ```
- **대형 배너 (사용자 지정 도련, 재단선 제외)**:
  ```text
  /raster-to-print 원본: @rollup_banner.png, 도련: 10mm, 재단선: 끄기
  ```
- **유럽 인쇄 표준 (`Coated FOGRA39`)**:
  ```text
  /raster-to-print 원본: @poster_highres.png, ICC: CoatedFOGRA39
  ```

---

## 기술 아키텍처 및 엔지니어링 과제 해결

```mermaid
flowchart TD
    classDef inputStyle fill:#2D3748,stroke:#4A5568,stroke-width:2px,color:#fff;
    classDef stage1Style fill:#2B6CB0,stroke:#2C5282,stroke-width:2px,color:#fff;
    classDef stage2Style fill:#319795,stroke:#285E61,stroke-width:2px,color:#fff;
    classDef stage3Style fill:#4C51BF,stroke:#3C366B,stroke-width:2px,color:#fff;
    classDef stage4Style fill:#6B46C1,stroke:#553C9A,stroke-width:2px,color:#fff;
    classDef outputStyle fill:#276749,stroke:#1C4532,stroke-width:2px,color:#fff;

    subgraph Inputs["입력 이미지"]
        IN["고해상도 포스터 / AI 생성 이미지<br/>(PNG / JPG)"]:::inputStyle
    end

    subgraph S1["Stage 1: 해상도 검증, QR 디코딩 및 2D 타일 분할 (inspect_image.py)"]
        INS["크기 확인, OpenCV QR 디코딩 및 적응형 2D 타일 분할<br/>(여백 기준 1536 px 분할: 세로/가로/대형 정사각형 지원)"]:::stage1Style
    end

    subgraph S2["Stage 2: Trace-First 전경 및 QR 벡터화 (trace_region.py)"]
        LOGO["로고·아이콘·제목 및 선명한 본문 (stroke >= 2.8px)<br/>(그라데이션 제거 + 2x/4x 슈퍼샘플링 + VTracer + 충실도 검증)"]:::stage2Style
        QR["QR 코드 모듈<br/>(90도 직각 폴리곤)"]:::stage2Style
    end

    subgraph S3["Stage 3: 레이어 재구성 및 원패스 마무리 검증 (finalize_svg.py)"]
        LAY["레이어 기반 벡터 재구성<br/>(300 DPI mm 규격 + 그라데이션)"]:::stage3Style
        FIN["원패스 겹침 검사 + 아웃라인 + 3mm 도련 + 2단계 시각 차이 검증<br/>(FontTools + resvg-py)"]:::stage3Style
        LAY --> FIN
    end

    subgraph S4["Stage 4: CMYK PDF/X-1a 내보내기 및 프리플라이트 (export_cmyk_pdf.py)"]
        CMYK["Ghostscript PDF/X-1a + pikepdf 프리플라이트<br/>(PDF 1.3 + DeviceCMYK + 100% K + TrimBox/BleedBox)"]:::stage4Style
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

### 실제 겪은 문제와 해결 방법

1. **긴 포스터나 대형 보드는 통째로 보면 흐려지고, 단순 분할은 글자를 반으로 자름**
   - *해결*: `<= 1800 px` 소형 배너는 분할 없이 `1×1`을 유지하고, 대형 이미지는 재단 전 실제 크기와 `1.25×` 단변 보호 기준으로 `1536 px` 단위의 2D 그리드를 계산합니다. 절단선 `±12%` 구간에서 여백 에너지를 검증해(깨끗한 여백이 없으면 단변 분할 중단) `8%` 오버랩을 적용합니다.
2. **폰트 대체로 인한 브랜드 왜곡과 그라데이션 직접 트레이싱 시 계단 현상(밴딩)**
   - *해결*: **광학 3계층 Trace-First 전략**을 적용합니다. 부드러운 배경/그라데이션은 네이티브 SVG로 유지(3mm 도련 지원·밴딩 없음)하고, 로고·아이콘·제목·선명한 텍스트(`stroke >= 2.8 px`)는 모두 `trace_region.py`로 직접 트레이싱합니다. 단색/그라데이션 평면 배경 제거, 50% 안티앨리어싱 임계값, 자동 `2×`/`4×` 슈퍼샘플링, 획 두께 검사(`< 2.8 px` 경고), `resvg-py` 충실도 검증(`IoU`·면적비·색차) 및 자동 보정을 수행하며 QR 코드는 90° 직각 폴리곤으로 유지합니다.
3. **초소형·흐린 AI 텍스트 폴백(다국어 CJK 및 브랜드 폰트 대응)**
   - *해결*: `stroke < 2.8 px`이거나 흐린 초소형 글자만 `outline_svg_text.py`(`fonttools` + `uharfbuzz`)로 폴백합니다. `--font-dir` 브랜드 폰트 우선 적용, Sans/Serif(`Noto Sans/Serif CJK` 자동 캐시), 4단계 굵기(`300`/`400`/`500`/`700`), `textLength` 줄 너비 보정을 지원하며 기호 폰트 제외 및 실제 문자 `cmap` 커버리지(`>= 90%`)를 검증합니다.
4. **트레이싱 영역 겹침에 의한 이중 렌더링 및 전체 레이아웃 틀어짐**
   - *해결*: `finalize_svg.py`가 트레이싱 그룹과 `<text>`의 경계 겹침을 픽셀 단위로 경고하며, `--source-image` 옵션으로 2단계 시각 차이 검증(Tier 1: 로고/QR 정밀 비교, Tier 2: 전체 구조 비교 및 3패널 붉은 차이 히트맵 `<stem>_diff.png`)과 2D 타일/QR 검증을 먼저 수행합니다.
5. **SVG의 CMYK 미지원, 4도 검정 번짐, Linux Ghostscript 권한 오류 및 출장 중 지역 오선택**
   - *해결*: Debian `colord` ICC 프로파일 탐색과 Ghostscript 10.08+ `--permit-file-read`를 지원하여 PDF/X-1a(PDF 1.3)로 변환하고 리치 블랙을 순흑 `100% K`로 정규화합니다. `pikepdf`로 `TrimBox`/`BleedBox`와 누락된 `/GTS_PDFX` `/OutputIntents`를 자동 삽입하고 Java 없는 프리플라이트를 수행하며, `--region auto`는 시간대보다 OS 로케일을 우선합니다.
6. **Chrome 없는 서버 환경 및 사진 콘텐츠 처리**
   - *해결*: 미리보기는 `resvg-py`, PDF는 `cairosvg` 폴백을 지원합니다. 전체 사진 이미지는 즉시 차단하며, 부분 사진이 포함된 혼합 레이아웃은 트레이싱하지 않고 사용자 확인을 거칩니다.

---

## 요구 사항 및 라이선스

- **[uv](https://docs.astral.sh/uv/)** (Python 패키지 자동 로드, Rust 불필요)
- **Google Chrome / Chromium** *(선택 사항: 없을 경우 `cairosvg` / `resvg-py` 사용)*
- **Ghostscript + ICC Profiles** *(CMYK PDF/X-1a 내보내기 시 필요)*: `sudo apt-get install -y ghostscript icc-profiles` (Linux) 또는 `brew install ghostscript` (macOS)

[MIT License](LICENSE)
