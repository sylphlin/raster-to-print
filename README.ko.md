# Raster to Print (`raster-to-print`)

> 고해상도 래스터 포스터·전단지·인포그래픽(`PNG` / `JPG`)을 Adobe Illustrator에서 바로 편집할 수 있는 100% 윤곽선 벡터 SVG와 상업 인쇄 표준 CMYK PDF/X-1a로 자동 변환합니다.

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
      <img src="assets/overview.png" alt="PNG 래스터 이미지를 윤곽선 벡터 SVG와 CMYK 인쇄 파일로 변환한 비교" />
      <br />
      <sub><b>출력 개요</b>: 순수 벡터 패스, 3 mm 도련, 코너 재단선, CMYK</sub>
    </td>
    <td align="center" width="50%">
      <img src="assets/before-after.png" alt="확대 Before / After 비교: 텍스트 윤곽선, 다색 로고, QR 코드" />
      <br />
      <sub><b>확대 비교</b>: 선명한 글꼴 윤곽선, 흰 틈 없는 로고, 90° 직각 QR 코드</sub>
    </td>
  </tr>
</table>

---

## 왜 `raster-to-print`가 필요한가요?

이미지 생성 AI를 쓰거나 `.ai` / `.psd` 원본 디자인 파일을 분실한 경우, 손에 남는 것은 평면 래스터 이미지(`PNG` / `JPG`)뿐입니다. 이를 그대로 상업 인쇄에 넘기거나 일반 자동 트레이싱 도구에 넣으면 다음과 같은 문제가 자주 발생합니다.

| 그냥 인쇄／일반 트레이싱 시 잠재 문제 | `raster-to-print`의 해결 방식 |
| :--- | :--- |
| **인쇄소 폰트 누락으로 레이아웃 깨짐·작은 글자 뭉개짐** | Trace-First 전략 적용(제목과 `>= 2.8 px` 선명한 텍스트는 직접 트레이싱해 원본 서체 유지). 초소형 텍스트만 다국어 CJK／`--font-dir` 브랜드 폰트로 폴백 후 **100% 윤곽선 변환**(`<text>` 요소 0개) |
| **기업 로고 비율 왜곡·인접 색상 사이 흰 틈 발생** | 단색／그라데이션 자동 배경 제거 + `2×/4×` 슈퍼샘플링 + `vtracer` 스택 스플라인 곡선으로 흰 틈을 없애고 `resvg-py`로 충실도 자동 검증 |
| **QR 코드 모서리가 둥글어져 인쇄 후 스캔 불가** | **90° 직각 폴리곤**으로 별도 재구성하고 내보내기 전 OpenCV로 스캔 가능 여부를 자동 검증 |
| **도련 부족으로 재단 후 흰 테두리 발생·실제 치수 및 재단선 누락** | 300 DPI 물리 `mm` 규격 기록, 사방 도련(기본 `3 mm`) 자동 확장 및 별도 레이어 코너 재단선 추가 |
| **RGB 파일 반려·검은 글자가 4도 검정으로 번짐** | `DeviceCMYK` **PDF/X-1a**(아시아 `JapanColor`／유럽 `FOGRA39`／북미 `GRACoL` 지원) 출력, 검은 텍스트·QR을 단색 **순흑 `100% K`**로 정규화 및 `pikepdf` 프리플라이트 수행 |
| **이중 겹침·위치 틀어짐 누락, 실사 사진 강제 벡터화로 품질 저하** | 아웃라인 전 트레이싱-텍스트 겹침 검사 및 2단계 시각 차이 히트맵 검증 수행. 전체 실사 사진·회화·3D는 **다이렉트 래스터 프리프레스**로 자동 전환하고 부분 사진은 절대 자동 트레이싱하지 않음 |

**Linux**와 **macOS** 모두에서 한 줄 명령으로 두 가지 인쇄용 산출물을 생성합니다.
1. **`<name>_print_bleed.svg`**: Adobe Illustrator에서 세부 수정할 수 있는 100% 윤곽선 순수 벡터 SVG.
2. **`<name>_print_cmyk.pdf`**: 인쇄소에 바로 전달할 수 있는 상업 인쇄 표준 CMYK PDF/X-1a.

---

## 빠른 시작

### 1. Antigravity Plugin 설치

```bash
agy plugin install https://github.com/sylphlin/raster-to-print
```

> [!NOTE]
> **요구 사항**: Python 3.10+ 및 [uv](https://docs.astral.sh/uv/)(필요한 Python 패키지를 자동으로 로드하므로 수동 `pip install`이나 Rust가 필요 없음). CMYK PDF/X-1a 내보내기 시에만 Ghostscript와 ICC 프로파일이 필요합니다.
> - **macOS**: `brew install ghostscript`
> - **Linux (Debian/Ubuntu)**: `sudo apt-get install -y ghostscript icc-profiles`
> - **브라우저(선택 사항)**: Chrome / Chromium이 없으면 자동으로 `resvg-py`(미리보기)와 `cairosvg`(PDF)로 폴백합니다.

### 2. Antigravity에서 실행

> [!IMPORTANT]
> **이미지는 반드시 `@파일`(예: `@poster_highres.png`) 또는 로컬 파일 경로로 지정해 주세요.** 채팅창에 이미지를 직접 드래그하거나 붙여넣기하면 플랫폼이 자동으로 압축하여 작은 글자와 QR 코드가 흐려집니다.

```text
/raster-to-print @poster_highres.png
```

### 변경 가능한 옵션

| 항목 | 기본값 | 지원 옵션 |
| :--- | :--- | :--- |
| **출력 형식** | `SVG + PDF` | `SVG + PDF`, `SVG`, `PDF` |
| **도련 (Bleed)** | 상하좌우 `3 mm` | 임의의 mm 값(`0mm`, `3mm`, `5mm`, `10mm` 등) |
| **코너 재단선** | `on`(`layer-crop-marks` 레이어, 도련 바깥쪽) | `on`, `off` |
| **지역 / ICC 표준** | `auto`(로케일 우선: 아시아 `JapanColor`, 유럽 `FOGRA39`, 북미 `GRACoL`) | `auto`, `asia`, `eu`, `na` 또는 사용자 지정 `.icc` 경로 |

### 주요 시나리오

- **한 줄 빠른 변환(전체 기본값)**:
  ```text
  /raster-to-print @poster_highres.png
  ```
- **아시아 인쇄 표준(`JapanColor`) 명시 지정**:
  ```text
  /raster-to-print 원본: @poster_highres.png, 지역: asia, 도련: 3mm, 출력: SVG + PDF
  ```
- **인쇄용 SVG만 내보내기(Illustrator 편집용)**:
  ```text
  /raster-to-print 원본: @poster_highres.png, 출력: SVG
  ```
- **대형 배너(10 mm 도련, 재단선 끄기)**:
  ```text
  /raster-to-print 원본: @rollup_banner.png, 지역: asia, 도련: 10mm, 재단선: 끄기
  ```
- **유럽 인쇄 표준(`Coated FOGRA39`)**:
  ```text
  /raster-to-print 원본: @poster_highres.png, ICC: CoatedFOGRA39
  ```

> [!TIP]
> OS 시스템 언어가 영어(`en_US`)이면서 한국·일본 등 아시아 인쇄소에 발주할 경우, `지역: asia` 또는 `ICC: JapanColor`를 명시하면 아시아 인쇄 색상 표준으로 확실하게 고정됩니다.

---

## 지원 소재 및 가드 규칙

| 소재 유형 | 지원 상태 | 처리 방식 |
| :--- | :--- | :--- |
| AI 생성 포스터, 전단지, 인포그래픽, 원페이저, 대형 세로 배너(예: `2:5`) | ✅ 최적 | Trace-First 벡터화, 도련·재단선 및 CMYK PDF/X-1a 전체 파이프라인 실행 |
| `.ai` / `.psd` 원본을 분실한 고해상도 완성 이미지 | ✅ 지원 | 편집 가능한 레이어 SVG 및 인쇄용 PDF 재구성 |
| 인물 사진·제품 실사 사진이 일부 포함된 혼합 레이아웃 | ✅ 하이브리드 | 사진 영역은 자동 트레이싱 없이 고해상도 래스터 레이어로 유지하고 로고·텍스트·QR만 순수 벡터화 |
| 순수 실사 사진, 수채화·유화·질감 일러스트, 실사형 3D 렌더링 | ✅ 래스터 직출력 | 벡터화 없이 `export_cmyk_pdf.py`로 자동 분기하여 `3 mm` 미러 도련·`100% K` 재단선 포함 **CMYK PDF/X-1a**(선택형 300 DPI CMYK TIFF 및 300/150 DPI 권장 크기 안내) 생성 |
| 저해상도 또는 채팅창에서 압축된 썸네일 이미지 | ❌ 자동 차단 | 중단 후 `@파일` 또는 로컬 고해상도 원본 경로 재입력을 안내 |

*(참고: 초소형 글자 `stroke < 2.8 px` 또는 원본이 흐린 텍스트는 폰트 윤곽선 변환으로 자동 폴백됩니다. 특수 상용 서체를 쓴 본문은 `--font-dir`로 브랜드 폰트 폴더를 지정하거나, 출력된 SVG를 Illustrator에서 미세 조정하세요.)*

---

## 처리 파이프라인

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
        CMYK["Ghostscript PDF/X-1a + pikepdf 프리플라이트 / CMYK TIFF<br/>(벡터 SVG·래스터 직출력 3 mm 미러 도련 + TrimBox/BleedBox)"]:::stage4Style
    end

    subgraph Deliverables["최종 인쇄 산출물"]
        OUT_SVG["Illustrator 편집용 SVG<br/>(<name>_print_bleed.svg)"]:::outputStyle
        OUT_PDF["인쇄소 전달용 CMYK PDF/X-1a<br/>(<name>_print_cmyk.pdf)"]:::outputStyle
    end

    IN --> INS
    INS --> LOGO
    INS --> QR
    INS -. "사진 / 회화 / 3D 직출력" .-> CMYK
    LOGO --> LAY
    QR --> LAY
    FIN --> OUT_SVG
    FIN --> CMYK
    CMYK --> OUT_PDF
```

---

## 프로젝트 구조

```text
raster-to-print/
├── plugin.json                  # Antigravity Plugin 매니페스트
├── assets/
│   ├── logo.svg                 # Plugin 벡터 아이콘
│   ├── overview.png             # 출력 개요 미리보기 이미지
│   └── before-after.png         # 확대 Before / After 비교 이미지
├── rules/
│   └── AGENTS.md                # 패키지된 클라이언트 실행 규칙
├── skills/
│   └── raster-to-print/
│       ├── SKILL.md             # Agent Skill 명세서
│       └── scripts/
│           ├── inspect_image.py         # 해상도 확인, QR 디코딩 및 적응형 2D 타일 분할
│           ├── trace_region.py          # Trace-First 그라데이션 제거, 획 두께 검사, VTracer 및 QR 추출
│           ├── outline_svg_text.py      # 초소형 글자 폴백 엔진 (--font-dir, 4단계 굵기, textLength)
│           ├── finalize_svg.py          # 원패스 겹침 검사, 아웃라인, 도련, 2단계 시각 차이 및 QR 검증
│           └── export_cmyk_pdf.py       # CMYK PDF/X-1a(SVG·래스터 직출력), CMYK TIFF 및 프리플라이트
├── tests/
│   └── test_raster_to_print.py  # 타일 분할, 로고 충실도, 다국어 CJK 폰트 및 CMYK PDF 오프라인 단위 테스트
├── LICENSE
└── README*.md
```

---

## 라이선스

본 프로젝트는 [MIT License](LICENSE)를 따릅니다.
