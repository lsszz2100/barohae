<div align="center">

<img src="docs/banner.svg" alt="Barohae: 말하는 순간 이미 시작됩니다 (그림)" width="100%">

<br>

![Windows 10 | 11](https://img.shields.io/badge/Windows-10%20%7C%2011-6ea8ff?style=flat-square)
![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-a07bff?style=flat-square)
[![License: MIT](https://img.shields.io/badge/License-MIT-5ee7df?style=flat-square)](LICENSE)

[English](README.md) · **한국어**

</div>

**Barohae**(바로해)는 Windows PC를 대신 조작하는 작은 위젯입니다. 말하거나 입력하면 고른 AI가 열고, 누르고, 쓰고, 검색합니다.

말이 끝날 때까지 기다리지 않습니다. "구글 열고 네이버에 접속해"라고 하면, 말하는 도중에 이미 구글이 열립니다.

## 주요 기능

| | |
|---|---|
| ⚡ **말하는 도중에 실행** | 정해진 단계부터 바로 시작하고, 이어지는 말은 하던 작업에 더합니다. |
| 🚀 **즉시 명령** | 사이트·앱 열기, 탭, 스크롤, 볼륨은 AI를 거치지 않습니다. |
| 🎯 **정확한 클릭** | 화면과 함께 버튼·링크의 실제 위치를 읽습니다. |
| 🖱️ **별도 포인터** | 빛나는 화살표가 작업 과정을 보여 줍니다. 내 마우스는 클릭하는 순간만 빌렸다가 제자리에 돌려놓습니다. |
| 🧠 **이어지는 기억** | 끄기 전까지 앞서 시킨 일과 결과를 기억합니다. AI를 바꿔도 이어집니다. |
| 🔁 **루틴** | 등록해 달라고 할 때만 저장하고, 부를 때만 실행합니다. |
| ⏱️ **시간 지정** | "30초 이상 내려줘"라고 하면 그 시간을 채웁니다. |
| 🛠️ **다시 시도** | 두세 번 다시 확인하고 다른 방법까지 써 본 뒤에만 안 된다고 말합니다. |

## 작동 방식

```mermaid
flowchart LR
    A["말하기"] --> B{"정해진 단계가 있나?"}
    B -- "아직" --> A
    B -- "간단한 일" --> C["바로 실행<br/>AI 없음"]
    B -- "화면을 봐야 하는 일" --> D["화면과 버튼 위치를<br/>AI에 전달"]
    D --> E["클릭 · 입력 · 열기"]
    E --> F{"끝났나?"}
    F -- "아니요" --> D
    F -- "예" --> G["짧은 답"]
```

보내기, 삭제, 결제처럼 되돌릴 수 없는 단계는 말이 끝날 때까지 기다립니다.

## 시작하기

Windows 10/11, [Python 3.11 이상](https://www.python.org/downloads/), Microsoft Edge 또는 Chrome이 필요합니다.

1. 이 저장소를 내려받습니다.
2. `setup.bat`을 실행합니다. 바탕 화면과 시작 메뉴에 Barohae 아이콘이 생깁니다.
3. Barohae를 켜고 톱니바퀴를 눌러 AI를 연결합니다.

### AI 연결

웹에서 로그인하거나 API 키를 붙여넣습니다. 실제로 확인된 뒤에만 저장되고, 쓸 수 있는 모델 목록에서 고를 수 있습니다.

| AI | 웹 로그인에 필요한 프로그램 | API 키 |
|---|---|---|
| Claude | Claude Code | [console.anthropic.com](https://console.anthropic.com) |
| GPT | Codex CLI | [platform.openai.com](https://platform.openai.com) |
| Gemini | Gemini CLI | [aistudio.google.com](https://aistudio.google.com) (무료 키 가능) |

구독 로그인을 다른 프로그램에서 쓰는 조건은 각 회사 약관을 확인해 주세요. 확실하지 않으면 API 키를 권합니다.

## 이렇게 말해 보세요

| 말 | 결과 |
|---|---|
| "구글 열고 네이버에 접속해" | 구글을 바로 열고 이어서 네이버를 엽니다 |
| "메모장 열고 안녕하세요 써줘" | 메모장을 열고 글을 씁니다 |
| "이 화면 30초 이상 내려줘" | 30초 이상 화면을 내립니다 |
| "이거 아침 루틴으로 등록해줘" | 방금 한 일을 루틴으로 저장합니다 |
| "아침 루틴 실행해줘" | 그 루틴을 실행합니다 |
| "멈춰" | 바로 멈춥니다 (`Esc` 두 번도 됩니다) |
| "음성 끄고 종료해" | Barohae를 끕니다 |

핀을 누르면 위젯이 그 자리에 고정됩니다. 옮기려면 핀을 풀고 끌어 주세요.

## 안전과 개인정보

> [!WARNING]
> **기본 설정은 묻지 않고 실행합니다.** 중요한 계정이 열려 있을 때는 설정의 "보내기·삭제 전에 물어보기"를 켜 주세요. 화면에 있는 글이 AI를 속이려 할 수 있습니다.

- 작업하는 동안 화면 이미지가 선택한 AI 회사로 전송됩니다. 음성은 브라우저의 음성 인식 서비스가 처리합니다.
- 무료 Gemini 키는 보낸 내용을 Google이 제품 개선에 쓸 수 있습니다.
- API 키는 Windows 계정으로 암호화(DPAPI)해 이 PC에만 저장하고 다시 표시하지 않습니다.
- 서버는 `127.0.0.1`에서만 열리고 다른 웹사이트의 요청을 거부합니다. 내 Windows 계정만 읽을 수 있는 키가 없으면 명령을 받지 않습니다.
- 작업 기록은 남기지 않습니다. 문제를 찾을 때만 `BAROHAE_LOG=1`로 켭니다.

## 개발

```powershell
.venv\Scripts\python -m pip install -e .[dev]
.venv\Scripts\python -m pytest
.venv\Scripts\ruff check .
```

## 라이선스

[MIT](LICENSE). 포함된 코드의 고지는 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)에 있습니다.
