<div align="center">

# Mac용 HWP · PDF · Word 변환 프로그램

### Word · 한글 · PDF를 서로 바꾸고, 맥에서 바로 고치는 문서 변환기

**폴라리스 오피스 없이도 `.hwp`를 열어 고치고, PDF·Word·한글로 내보냅니다.**

![platform](https://img.shields.io/badge/macOS-000000?style=flat-square&logo=apple&logoColor=white)
![python](https://img.shields.io/badge/Python-3.9+-3776AB?style=flat-square&logo=python&logoColor=white)
![formats](https://img.shields.io/badge/DOCX%20%C2%B7%20HWP%20%C2%B7%20HWPX%20%C2%B7%20PDF-4493F8?style=flat-square)

[빠른 시작](#빠른-시작) · [무엇을 바꿀 수 있나](#무엇을-바꿀-수-있나) · [편집기 앱](#편집기-앱) · [어떻게 동작하나](#어떻게-동작하나) · [알려진 한계](#알려진-한계) · [FAQ](#faq)

</div>

---

Word, 한글, PDF를 오가는 문서를 한 곳에서 다루려고 만든 맥용 도구예요. 웹 서비스가 아니라 **내 컴퓨터에서만** 돌아가고, 문서는 밖으로 나가지 않아요.

- 명령어 한 줄로 변환하거나
- 앱 창에서 `.hwp`·`.docx`·`.pdf`를 열어 글자와 서식을 고친 뒤 새 파일로 내보낼 수 있어요.

## 무엇을 바꿀 수 있나

| 원본 ＼ 결과 | PDF | Word (.docx) | 한글 (.hwpx) |
| --- | :---: | :---: | :---: |
| **Word (.docx)** | ✅ | – | ✅ |
| **한글 (.hwp)** | ✅ | ✅ | ✅ |
| **한글 (.hwpx)** | ✅ | ✅ | – |
| **PDF** | – | ✅ | ✅ |

지원하는 문서 요소: 글자 서식, 표(테두리·배경색·여백·세로 정렬), 그림, 머리말·꼬리말, 쪽 번호, 글상자.

## 빠른 시작

### 1. 설치

```bash
git clone https://github.com/kimgeonukim/mac-hwp-pdf-docx-converter.git
cd mac-hwp-pdf-docx-converter
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

PDF를 만들 때는 [LibreOffice](https://www.libreoffice.org/)가 필요해요. `brew install --cask libreoffice`로 설치하면 됩니다.

### 2. 변환

```bash
.venv/bin/python -m docconv 보고서.hwp pdf       # 한글 → PDF
.venv/bin/python -m docconv 보고서.docx hwpx     # Word → 한글
.venv/bin/python -m docconv 계약서.pdf docx      # PDF → Word
.venv/bin/python -m docconv 보고서.hwp docx -o ~/Desktop   # 저장 폴더 지정
```

없는 조합을 요청하면 가능한 변환을 알려 줘요.

## 편집기 앱

변환 전에 내용을 고치고 싶을 때 쓰는 창이에요.

```bash
.venv/bin/python -m docconv.app 보고서.hwp
```

| 할 수 있는 일 | 설명 |
| --- | --- |
| 열기 | `.hwp` `.hwpx` `.docx` `.pdf` |
| 글자 고치기 | 입력·삭제·붙여넣기(글자만 붙여 넣어 서식이 섞이지 않아요) |
| 서식 | 굵게·기울임·밑줄, 글자 크기(pt), 글자 색, 정렬, 실행 취소 |
| 내보내기 | PDF · Word · 한글(HWPX), **항상 새 파일**로 저장 |

> **원본은 바뀌지 않아요.** 같은 경로로 내보내려 하면 막아요.

표 구조와 그림을 고치는 기능은 아직 없어요. 지금은 글자와 서식 수정에 맞춰져 있어요.

### Finder에서 바로 쓰기

**앱으로 열기** — 파일을 우클릭 → *다음으로 열기* → DocConv. 앱이 켜져 있어도, 꺼져 있어도 그 파일이 열려요. (`.hwp` `.hwpx` `.docx` `.pdf`. 기본 앱은 바꾸지 않아요.)

**우클릭 한 번으로 변환** — 아래를 한 번 실행하면 파일 우클릭 → *빠른 동작*에 변환 메뉴가 생겨요.

```bash
APP="$PWD/dist/DocConv.app" ./install_quick_actions.sh
```

- DocConv: PDF로 변환
- DocConv: Word로 변환
- DocConv: 한글(HWPX)로 변환

결과는 원본과 같은 폴더에 저장되고 알림이 떠요. 여러 파일을 한 번에 골라도 돼요. 앱을 옮기면 스크립트를 다시 실행하세요. 메뉴가 안 보이면 *시스템 설정 → 키보드 → 키보드 단축키 → 서비스*에서 항목을 켜세요.

### 맥 앱(.app)으로 묶기

```bash
./build_app.sh
```

`dist/DocConv.app`이 만들어져요(파일 연결 설정과 서명 포함). 서명이 없어서 처음 열 때 **우클릭 → 열기**를 눌러야 해요.

## 어떻게 동작하나

```
 .hwp ─┐                                          ┌─ .docx
 .hwpx ┼─ 읽기 ─▶  공통 문서 모델  ─▶ 쓰기 ───────┼─ .hwpx
 .docx ┤        (문단·표·그림·머리말…)             └─ .pdf  (DOCX → LibreOffice)
 .pdf ─┘
```

모든 형식을 한 번 **공통 문서 모델**로 읽고, 거기서 원하는 형식으로 써요. 형식이 하나 늘 때마다 읽기/쓰기만 추가하면 돼요.

- **HWP 읽기**: 바이너리(OLE) 구조를 직접 해석해요. 외부 변환기에 기대지 않아요.
- **HWPX 쓰기**: 빈 HWPX 템플릿에 문단·표·그림을 채워 넣어요.
- **PDF 만들기**: DOCX를 만든 뒤 LibreOffice로 변환해요. 한글 폰트가 비는 문제는 전용 `fonts.conf`로 해결했어요.
- **편집기**: 문서 모델을 HTML로 보여 주고, 고친 내용만 원본 모델에 되돌려 반영해요(고치지 않은 부분은 그대로 유지).

```
docconv/
├─ hwp_reader.py   HWP 5.x 바이너리 읽기
├─ hwpx_reader.py  hwpx_writer.py   HWPX 읽기/쓰기
├─ docx_reader.py  docx_writer.py   DOCX 읽기/쓰기
├─ engine.py       변환 경로 선택과 PDF 변환
├─ htmlmap.py      모델 ↔ 편집기 HTML
└─ app/            편집기 서버와 창
```

## 검증

```bash
.venv/bin/python tests/regress.py
```

모든 변환 경로, HWPX 규격 검사, PDF의 한글 글꼴, 편집기 왕복(열기 → 저장 시 내용 변화 0)을 확인해요.

## 알려진 한계

- **한컴에서의 모양**은 한컴 오피스를 쓰는 사람의 확인에 의존해요. 규격 검사를 통과해도 한컴이 다르게 그릴 수 있어요.
- 도형 안의 도형, 꾸밈용 도형은 글자가 없으면 빠져요.
- `.hwp`로 **저장**하는 것은 아직 없어요. 한글 형식은 `.hwpx`로 내보내요.
- 쪽 수가 원본과 다를 수 있어요(줄 배치를 다시 계산해서요).

## FAQ

**Q. 문서가 외부로 전송되나요?**
아니요. 편집기 서버는 `127.0.0.1`에서만 열리고, 실행할 때마다 만든 비밀 토큰이 있어야 응답해요.

**Q. 앱이 안 열려요.**
터미널에서 `DOCCONV_DEBUG=1 dist/DocConv.app/Contents/MacOS/DocConv`로 실행하면 어떤 요청이 실패하는지 보여요.

**Q. PDF 변환이 실패해요.**
LibreOffice가 설치돼 있는지 확인하세요(`/Applications/LibreOffice.app`).

## 라이선스와 출처

`docconv/data/Skeleton.hwpx`는 [python-hwpx](https://github.com/airmang/python-hwpx)(Apache-2.0)에서 가져온 템플릿이에요. 자세한 내용은 `docconv/data/NOTICE.txt`를 보세요.
