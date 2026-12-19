# Raster to Print (`raster-to-print`)

> 고해상도 래스터 포스터·전단지·인포그래픽(`PNG` / `JPG`)을 Adobe Illustrator에서 바로 편집할 수 있는 100% 윤곽선 벡터 SVG와 상업 인쇄 표준 CMYK PDF/X-1a로 자동 변환합니다.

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
| **로고 왜곡·내부 흰 하이라이트 뚫림·인접 색 사이 흰 틈 발생** | 경계 Flood-Fill 및 그라데이션 배경 제거(내부 흰색 하이라이트와 연한 크림색 보존) + `2×/4×` 슈퍼샘플링 + `vtracer` 스택 스플라인, `resvg-py` 충실도 자동 검증 |
| **QR 코드 모서리가 둥글어지거나 중앙 브랜드 로고가 손실되어 스캔 불가** | 일반·브랜드 로고 QR 코드 모두 **90° 직각 폴리곤**(`--sharp`, 중앙 로고 및 색상 보존)으로 트레이싱하고 `zxing-cpp`(OpenCV 폴백)로 원본 대비 페이로드 일치 여부를 자동 검증 |
| **도련 부족·대형 비율 왜곡·스티커 칼선 누락** | 물리 `mm` 규격(`--fit contain|cover`, 시청 거리 DPI, `5080 mm` 초과 자동 축척 지원), 사방 도련(기본 `3 mm`), 코너 재단선 및 선택형 순수 벡터 `--die-cut-mm` 칼선 자동 생성 |
| **RGB 반려·PDF 래스터 손실 압축·검은 글자 4도 번짐** | 무손실 `FlateEncode` `DeviceCMYK` **PDF/X-1a**(아시아 `JapanColor`／유럽 `FOGRA39`／북미 `GRACoL`, Ghostscript `default_cmyk.icc` 폴백) 출력, 검은 텍스트·QR을 **순흑 `100% K`**로 정규화 및 `pikepdf` 프리플라이트 |
| **브랜드 CIS 미세 변형·마스코트 눈/선 왜곡·텍스트 누락·PDF 렌더링 오류** | `verify_print.py`로 SVG와 **최종 CMYK PDF TrimBox 실측 렌더링**을 원본 대조(원본 해상도 CIS 검증, 세밀 격자 최악 패치 SSIM/Edge F1, P95 경계 이동, 브랜드 색 보존, 누락 탐지, 200–300% `_audit_sheet.png`) |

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
> - **Windows**: **WSL2**를 통해 실행하세요(위 Linux 설치 방법 참조).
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
| 순수 실사 사진, 소프트 셰이딩 2.5D 일러스트, 수채화·유화, 3D 렌더링 | ✅ 래스터 직출력 | 벡터화 없이 해상도 부족 시 `upscale_image.py`로 로컬 무API 초해상도(`ncnn` / `onnxruntime` Real-ESRGAN, 오프라인 시 Lanczos)를 수행한 뒤 `export_cmyk_pdf.py`로 무손실 **CMYK PDF/X-1a**(단색／미러 도련, `--fit`, `--die-cut-mm` 칼선, `5080 mm` 초과 자동 축척, 선택형 CMYK TIFF) 생성 |
| 저해상도 또는 채팅창에서 압축된 썸네일 이미지 | ❌ 자동 차단 | 중단 후 `@파일` 또는 로컬 고해상도 원본 경로 재입력을 안내 |

*(참고: 초소형 글자 `stroke < 2.8 px` 또는 원본이 흐린 텍스트는 폰트 윤곽선 변환으로 자동 폴백됩니다. 특수 상용 서체를 쓴 본문은 `--font-dir`로 브랜드 폰트 폴더를 지정하거나, 출력된 SVG를 Illustrator에서 미세 조정하세요.)*

---

## Gemini Nano Banana 3 네이티브 SVG 기능과의 차이

### 어떤 도구를 선택할까요?

- **Gemini Nano Banana 3 선택**: **0→1 아이디어 발상**, 새 디자인 생성, 웹·발표 자료 등 화면 표시용 경량 벡터 그래픽 제작.
- **`raster-to-print` 선택**: **이미 완성된 래스터 시안이 있는 경우**, 원본 형태와 레이아웃을 충실히 유지한 Illustrator 편집용 순수 윤곽선 벡터 SVG나 인쇄소에 바로 넘길 수 있는 CMYK PDF/X-1a가 필요할 때.

### 핵심 차이 비교

기존 래스터 포스터를 Nano Banana 3로 직접 SVG 변환하면 저해상도 래스터 패치 삽입(비순수 벡터), 로고 왜곡 또는 텍스트 치환, 서체 불일치, 단일 턴 출력 토큰 상한, 텍스트 윤곽선 미변환, 상업 인쇄 규격 누락 문제가 발생하기 쉽습니다.

| 비교 항목 | Gemini Nano Banana 3 (네이티브 SVG / 8K) | `raster-to-print` |
| :--- | :--- | :--- |
| **적합한 단계** | **0→1 크리에이티브 생성**: 처음부터 새 시안을 만들거나 웹·슬라이드용 경량 벡터를 제작 | **기존 원고의 인쇄 완고화**: 보유한 래스터 원고(AI 생성 이미지·원본 분실)를 고충실도 벡터 및 상업 인쇄 파일로 변환 |
| **벡터 순도 (PNG → SVG)** | **혼합 래스터 패치 (유사 벡터)**: 기존 PNG를 SVG로 변환할 때 아이콘·일러스트·QR 코드 같은 복잡한 영역은 원본을 크게 다운스케일한 base64 PNG `<image>`로 삽입한 뒤 `<clipPath>`로 오려 붙여 넣음(여러 요소에 중복 삽입되어 파일 용량이 급증하기도 함). 본질적으로 '벡터 껍데기 + 저해상도 래스터 패치' 구조 | **100% 순수 벡터 패스**: 그래픽 원고의 로고·아이콘·제목·90° 직각 QR 코드를 모두 실제 벡터 `<path>`로 변환해 **삽입 래스터 `<image>` 0개**를 달성(실사 사진이 포함된 혼합 레이아웃만 의도적으로 원본 해상도 사진 레이어를 유지). 중복 패치 없는 깔끔한 구조 |
| **로고 및 서체 충실도** | **로고 왜곡 또는 텍스트 치환**: 단일 턴으로 패스를 재생성하므로 복잡하거나 비표준인 로고는 획 비율이 틀어지기 쉽고, 브랜드 워드마크가 일반 `<text>`로 바뀌기도 함.<br>**서체 불일치**: 폰트 파일에 의존해 렌더링하므로 사용자 지정 폰트를 지원하더라도 실무에서는 원 디자이너의 폰트 파일이 없거나(AI 생성 글자는 대응 폰트가 없음) 서체 스타일이 달라지기 쉬움 | **로고 픽셀 단위 트레이싱**: Trace-First 전략으로 브랜드 로고와 워드마크를 원본 픽셀에서 직접 트레이싱하고 재렌더링 검증해 형태를 정밀하게 보존.<br>**원본 폰트 없이도 재현**: 선명한 텍스트(`>= 2.8 px`)는 직접 트레이싱해 글꼴과 자간을 그대로 유지하고, 초소형 글자만 폰트 재구성으로 폴백 |
| **복잡한 포스터·대형 출력** | **단일 턴 토큰 상한 제약**: 모델 출력 토큰 상한(현재 65k output tokens)으로 인해 요소가 많은 포스터는 전체를 순수 벡터로 생성할 수 없으며, 초과 시 출력 절단(파일 손상)·글자 누락·래스터 패치 회귀가 발생하기 쉬움.<br>**대형 인쇄 해상도 상한**: 변환 SVG 안의 저해상도 패치는 확대 시 계단 현상과 깨짐이 발생. 순수 래스터 출력도 해상도 상한(현재 8K, 3:4 `7,008 × 9,344 px` 기준)에 묶여 300 DPI 정밀 인쇄 약 `59 × 79 cm`(A1 미만), 150 DPI 전시 출력 약 `119 × 158 cm`(약 2A0 근접)로 3~6 m 무대 백월이나 대형 옥외 출력에는 부족 | **단일 턴 토큰 제한 없음**: `trace_region.py --out`이 대용량 벡터 조각을 디스크에 직접 기록하고, 에이전트는 경량 스켈레톤 SVG(`data-include`)만 작성해 `finalize_svg.py` / `assemble_svg.py`가 로컬에서 토큰 낭비 없이 자동 조립.<br>**순수 벡터로 인쇄 크기 제한 없음**: 모든 요소가 순수 벡터 패스이므로 이론상 물리적 크기 상한이 없으며 A0, 수 미터급 무대 백월, 대형 옥외 출력까지 무손실 확대 가능 |
| **상업 프리프레스 규격** | **텍스트 윤곽선 미변환으로 직접 인쇄 불가**: 네이티브 SVG에 편집 가능한 `<text>`와 클라우드 폰트 참조(`@import` Google Fonts 등)가 남아 오프라인 Illustrator나 인쇄소 RIP에서 폰트 누락·레이아웃 깨짐 발생.<br>**물리 레이아웃 규격 부재**: 디지털 RGB 전용이며 물리 `mm` 치수·도련·재단선 미포함.<br>**CMYK 패키징 및 프리플라이트 부재**: 지역 인쇄 ICC, 순흑 `100% K` 정규화, PDF/X-1a 내보내기 및 사전 자동 검사 미지원 | **텍스트 100% 윤곽선 패스 변환**: 트레이싱 및 폰트 보완 텍스트를 모두 벡터 패스로 변환(잔여 `<text>` 요소 0개 검증)해 인쇄 시 폰트 깨짐을 원천 차단.<br>**물리 치수 및 도련 기본 내장**: 300 DPI 물리 `mm` 치수, 사방 도련(기본 `3 mm`), 독립 레이어 사각 재단선을 자동 기록.<br>**완전한 CMYK 패키징 및 프리플라이트**: 지역 표준(`JapanColor` / `FOGRA39` / `GRACoL`) CMYK PDF/X-1a 내보내기, 검정 글자·QR의 순흑 `100% K` 정규화 및 `pikepdf` 자동 프리플라이트 제공 |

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

    subgraph S1["Stage 1: 해상도 검증, 멀티 전략 QR 디코딩 및 2D 타일 분할 (inspect_image.py)"]
        INS["크기 확인, zxing-cpp/OpenCV 다중 스케일 QR 디코딩 + JSON 매니페스트 및 적응형 2D 타일 분할<br/>(여백 기준 1536 px 분할: 세로/가로/대형 정사각형 지원)"]:::stage1Style
    end

    subgraph S2["Stage 2: Trace-First 전경 및 브랜드 QR 벡터화 (trace_region.py)"]
        LOGO["로고·아이콘·제목 및 선명한 본문 (stroke >= 2.8px)<br/>(그라데이션 제거 + 2x/4x 슈퍼샘플링 + VTracer --out 저장 + 충실도 검증)"]:::stage2Style
        QR["일반 및 브랜드 로고 QR 코드<br/>(--sharp 90도 폴리곤 + 중앙 로고 보존 -> .svgfrag)"]:::stage2Style
    end

    subgraph S3["Stage 3: 경량 스켈레톤 SVG 및 원패스 조립·마무리 검증 (assemble_svg.py / finalize_svg.py)"]
        LAY["경량 편집용 스켈레톤 SVG<br/>(300 DPI mm 규격 + 그라데이션 + data-include 조각 참조)"]:::stage3Style
        FIN["원패스 자동 조립 + 겹침 검사 + 아웃라인 + 3mm 도련 + 시각 차이·QR 일치 검증<br/>(FontTools + resvg-py + 원본/미리보기 QR 페이로드 대조)"]:::stage3Style
        LAY --> FIN
    end

    subgraph S4["Stage 4: 로컬 초해상도, CMYK PDF/X-1a 및 최종 교정 검증 (upscale_image.py / export_cmyk_pdf.py / verify_print.py)"]
        CMYK["로컬 Real-ESRGAN ONNX/ncnn 초해상도 + 무손실 PDF/X-1a + TrimBox 실측 교정 검증<br/>(스마트 도련·칼선·5080 mm 초과 축척 + CIS/마스코트 윤곽·누락 감사 시트)"]:::stage4Style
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
├── skills/
│   └── raster-to-print/
│       ├── SKILL.md             # Agent Skill 명세서
│       └── scripts/
│           ├── inspect_image.py         # 해상도·그라데이션 판별, 시청 거리 DPI 계산, QR 디코딩/일치 검증 및 2D 분할
│           ├── trace_region.py          # Flood-Fill/그라데이션 제거, VTracer, 구조 인식 QR 벡터 재구성 (--mode qr-reconstruct)
│           ├── assemble_svg.py          # 로컬 제로 토큰 SVG 조각 조립 + 로컬 <image> 자동 Data URI 인라인
│           ├── outline_svg_text.py      # 다국어 cmap 폴백 아웃라인 엔진 (--cjk-variant, --font-dir, .notdef 검사, -o)
│           ├── finalize_svg.py          # 자동 조립, 아웃라인, --preset A0..A5 비율 확장, 도련, 감사 시트 및 QR 검증
│           ├── upscale_image.py         # 로컬 무API 초해상도 (ncnn/ONNX Real-ESRGAN, 심리스 타일링, QR 가드레일)
│           ├── verify_print.py          # 종단간 CIS/마스코트/PDF TrimBox 검증 (이비율 정렬, --ignore-region)
│           └── export_cmyk_pdf.py       # 무손실 CMYK PDF/X-1a (--preset, --fit auto, 벡터 Preflight, ICC 경고, 칼선)
├── tests/
│   └── test_raster_to_print.py  # 타일 분할, Flood-Fill, 조립, QR, 초해상도, 칼선, 종단간 검증 및 PDF 테스트
└── README*.md
```
