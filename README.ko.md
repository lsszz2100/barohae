<div align="center">

<img src="docs/banner.svg" alt="Barohae: 말하는 순간 이미 시작됩니다 (그림)" width="100%">

<br>

![Windows 10 | 11](https://img.shields.io/badge/Windows-10%20%7C%2011-6ea8ff?style=flat-square)
![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-a07bff?style=flat-square)
![Claude | GPT | Gemini](https://img.shields.io/badge/AI-Claude%20%7C%20GPT%20%7C%20Gemini-ff9ec7?style=flat-square)
[![License: MIT](https://img.shields.io/badge/License-MIT-5ee7df?style=flat-square)](LICENSE)

[English](README.md) · **한국어**

[실제 화면](#실제로-이렇게-움직입니다) · [속도](#얼마나-빠른가요) · [시작하기](#시작하기) · [이렇게 말해 보세요](#이렇게-말해-보세요) · [맥](#맥에서-쓰고-싶다면) · [내 것으로 바꾸기](#내-것으로-바꾸기) · [자주 묻는 질문](#자주-묻는-질문)

</div>

**하고 싶은 일을 말하세요. 클릭은 바로해가 합니다.**

Barohae(바로해)는 Windows 바탕 화면 위에 떠 있는 작은 위젯입니다. 말하거나 글로 부탁하면 화면을 보고, 자기 포인터를 움직여 누르고, 쓰고, 끝나면 알려 줍니다. AI는 이미 쓰고 계신 **Claude, GPT, Gemini** 중에서 고르면 됩니다.

## 실제로 이렇게 움직입니다

> *"말차 라테랑 레몬 케이크 담고 김하늘 이름, sky@example.com, 12시 30분으로 주문해줘"*

<img src="docs/demo-ko.gif" alt="바로해가 메뉴 두 개를 담고 이름과 이메일, 시간을 입력해 주문을 마치는 모습" width="100%">

한 문장으로 메뉴 두 개, 이름과 이메일, 찾아갈 시간까지 **8초**에 끝냈습니다. 배속하지 않은 실제 속도이고, 마우스는 아무도 만지지 않았습니다.

<details>
<summary>어떻게 녹화했나요?</summary>
<br>

꾸민 화면이 아니라, 빈 시험용 브라우저에서 Claude Sonnet 5.6이 실제로 작업한 모습입니다. AI는 페이지 화면만 보았고, 클릭과 입력도 모두 스스로 했습니다. 페이지와 위젯, 포인터를 실시간으로 담아 한 화면으로 합쳤습니다. 가게와 손님은 지어낸 것이라 개인정보는 없습니다.

</details>

<table>
<tr>
<td width="50%" align="center"><img src="docs/widget-working-ko.png" alt="작업 중인 위젯" width="320"><br><sub><b>작업 중에는</b> 지금 하는 일이 보이고, 언제든 멈출 수 있습니다.</sub></td>
<td width="50%" align="center"><img src="docs/widget-answer-ko.png" alt="답을 보여 주는 위젯" width="320"><br><sub><b>끝나면</b> 결과를 말해 줍니다. 답이 길면 아래로 늘어납니다.</sub></td>
</tr>
</table>

## 이런 점이 좋습니다

| | |
|---|---|
| ⚡ **말하는 도중에 시작합니다** | "구글 열고 네이버에 접속해"라고 하면, 뒷말을 하는 동안 이미 구글이 열립니다. |
| 🚀 **간단한 일은 AI 없이 합니다** | 사이트·앱 열기, 탭, 스크롤, 볼륨은 PC에서 바로 처리해 빠르고 돈이 들지 않습니다. |
| 🎯 **누를 곳을 정확히 누릅니다** | 화면 그림과 함께 버튼·링크의 실제 위치를 읽습니다. |
| 🖱️ **포인터가 따로 있습니다** | 빛나는 화살표가 과정을 보여 줍니다. 내 마우스는 클릭하는 순간만 빌렸다가 제자리에 돌려놓습니다. |
| 🧠 **앞서 한 일을 기억합니다** | "아까 그거 다시", "그거 말고 다른 거"가 통합니다. 끄기 전까지 기억하고 AI를 바꿔도 이어집니다. |
| 🔁 **루틴을 배웁니다** | 방금 한 일을 등록해 달라고 하면, 다음부터 이름만 불러도 실행합니다. |
| ⏱️ **시간을 지킵니다** | "30초 이상 내려줘"라고 하면 정말 30초를 채웁니다. |
| 🛠️ **쉽게 포기하지 않습니다** | 두세 번 다시 보고 다른 방법까지 써 본 뒤에만 안 된다고 말합니다. |

## 얼마나 빠른가요?

평범한 Windows 10 PC에서 AI마다 같은 일 세 가지를 시켜 쟀습니다. 단위는 초이고, 앞 숫자는 첫 반응, **굵은 숫자는 끝날 때까지** 걸린 시간입니다.

| AI (모델) | 화면을 보고 질문에 답하기 | 버튼 하나 누르기 | 주문서 전체 작성하고 보내기 |
|---|:---:|:---:|:---:|
| **Claude** (Sonnet 5.6, 웹 로그인) | 1.2 → **1.5** | 1.1 → **3.7** | 1.9 → **7.9** |
| **GPT** (6.1 terra, 웹 로그인) | 1.2 → **1.4** | 1.3 → **4.5** | 1.4 → **8.3** |
| **Gemini** (3.1 Flash-Lite, 무료 키) 🏆 *Gemini 중 가장 빠름* | 2.0 → **2.1** | 1.8 → **2.6** | 1.7 → **6.1** |
| **Gemini** (3.5 Flash-Lite, 무료 키) | 4.8 → **4.9** | 3.3 → **3.9** | 1.4 → **9.8** |
| **AI가 필요 없는 일** ("유튜브 열어줘") | – | – | 약 **0.001**초 만에 Windows에 전달 |

<sub>2026년 12월, 글로 부탁해 3번씩 잰 가운데 값입니다. 클릭과 주문은 모두 정확했고, Gemini 3.1 Flash-Lite는 질문 3번 중 1번 틀렸습니다. 말로 할 때는 말이 끝났는지 확인하는 시간이 더해집니다(뜻이 분명한 단계 약 0.5초, 끝난 문장 1.2초). 인터넷, 요금제, PC 상태에 따라 달라집니다.</sub>

<details>
<summary><b>Gemini는 어떤 모델이 가장 빠른가요?</b> 무료 키로 10개 모델을 비교했습니다</summary>
<br>

| 모델 | 아주 짧은 답 | 실제 작업 |
|---|:---:|---|
| 🏆 **3.1 Flash-Lite** | **0.9초** | 가장 빠름, 9번 중 8번 정확 |
| **3.5 Flash-Lite** | 1.8초 | 조금 느림, 9번 모두 정확 |
| **4 Hydrogen** | 3.7초 | 질문 9.2초, 클릭 5.3초 (한 번씩, 모두 정확). 무료 키는 하루 20회 |
| **4 Helium** | 4.5~17.5초 | 질문이나 클릭 하나에 약 28초, 주문서는 40초 안에 못 끝냄 |
| 3.5 Flash, 3.6 Flash | 11~12초, 또는 30초 안에 답 없음 | 시험 안 함 |
| 3.7 Flash, 3.8 Flash | 과부하, 또는 30초 안에 답 없음 | 3.8 Flash는 40초 안에 답 없음 |
| 4 Carbon, 4 Neon | 무료 한도 초과로 거절 | 시험 안 함 |

<sub>2026년 12월 하루 저녁에 잰 값이고, 짧은 답은 모델마다 한두 번씩 쟀습니다. 요청할 때마다 시간 차이가 컸고, 유료 키는 시험하지 않았습니다. 내 키로 쓸 수 있는 모델은 설정의 목록에 나옵니다.</sub>

</details>

**무엇을 고를까요?** 시험에서 Claude Sonnet과 GPT는 둘 다 빠르고 모두 정확했습니다. 무료 Gemini 키라면 Flash-Lite를 고르세요. 속도는 3.1, 정확도는 3.5가 낫습니다. 언제든 바꿔도 대화는 이어집니다.

## 시작하기

**준비물:** Windows 10 또는 11, [Python 3.11 이상](https://www.python.org/downloads/), 그리고 Claude·GPT·Gemini 중 하나의 계정

1. 초록색 **Code** 버튼 → *Download ZIP*으로 **내려받아** 압축을 풉니다.
2. **`Barohae.vbs`를 더블클릭**합니다. 처음 한 번만 설치 창이 나오고, 그다음부터는 검은 창 없이 위젯만 열립니다.
3. **설정(막대 두 줄 모양) 버튼**을 눌러 AI를 고르고 연결합니다.

바탕 화면과 시작 메뉴에 아이콘을 두고 싶으면 `setup.bat`을 한 번 실행하세요.

### AI 연결하기

두 가지 방법이 있고, 둘 다 실제로 되는지 확인한 뒤에만 저장합니다.

- **웹에서 로그인:** 브라우저가 열리면 로그인만 하면 됩니다. 각 회사의 전용 프로그램이 설치되어 있어야 합니다.
- **API 키 붙여넣기:** 내 Windows 계정으로 암호화해 저장하고 다시 보여 주지 않습니다.

연결되면 내 계정에서 쓸 수 있는 모델을 골라 쓸 수 있습니다.

| AI | 웹 로그인에 필요한 프로그램 | API 키 |
|---|---|---|
| Claude | Claude Code | [console.anthropic.com](https://console.anthropic.com) |
| GPT | Codex CLI | [platform.openai.com](https://platform.openai.com) |
| Gemini | Gemini CLI | [aistudio.google.com](https://aistudio.google.com) (무료 키 가능) |

<sub>구독 로그인을 다른 프로그램에서 써도 되는지는 각 회사 약관을 확인해 주세요. 확실하지 않으면 API 키를 권합니다.</sub>

<div align="center">
<img src="docs/settings-ko.png" alt="설정 화면: 언어, AI, 웹 로그인 또는 API 키, 모델" width="300">
<br>
<sub>작은 설정 화면 하나에서 모두 정합니다.</sub>
</div>

## 이렇게 말해 보세요

정해진 명령어는 없습니다. 평소 말투로 말하면 뜻을 알아듣습니다.

| 말 | 결과 |
|---|---|
| "구글 열고 네이버에 접속해" | 구글을 바로 열고 이어서 네이버를 엽니다 |
| "여기서 제일 싼 게 뭐야?" | 화면을 읽고 답합니다 |
| "메모장 열고 안녕하세요 써줘" | 메모장을 열고 글을 씁니다 |
| "이 화면 30초 이상 내려줘" | 30초 이상 화면을 내립니다 |
| "이거 아침 루틴으로 등록해줘" | 방금 한 일을 루틴으로 저장합니다 |
| "아침 루틴 실행해줘" | 그 루틴을 실행합니다 |
| "멈춰" | 바로 멈춥니다 (`Esc` 두 번도 됩니다) |
| "음성 끄고 종료해" | 바로해를 끕니다 |

핀을 누르면 위젯이 그 자리에 고정됩니다. 옮기려면 핀을 풀고 끌어 주세요. 음성과 메뉴, 즉시 명령은 한국어와 영어를 지원합니다. 처음에는 Windows 언어를 따르고, 설정 위쪽에서 바꿀 수 있습니다. 글로는 다른 언어로도 부탁할 수 있습니다.

## 브라우저에서만 되나요?

**아닙니다. Windows 바탕 화면의 프로그램에서 두루 쓸 수 있습니다.** 메모장, 엑셀, 파일 탐색기, 메신저, 어떤 웹 브라우저든 사람처럼 화면을 보고 마우스와 키보드로 조작합니다.

Windows에 들어 있는 Microsoft Edge는 작은 위젯 창을 그리고 음성을 글로 바꾸는 일만 합니다. Edge가 없으면 Chrome이 대신합니다. 평소에는 어떤 브라우저를 쓰셔도 됩니다.

다만 *관리자 권한*으로 실행한 프로그램은 Windows가 막아 조작할 수 없습니다.

## 작동 방식

```mermaid
flowchart LR
    A["말하거나 입력"] --> B{"할 일이 정해졌나?"}
    B -- "아직" --> A
    B -- "간단한 일" --> C["바로 실행<br/>AI 없음"]
    B -- "화면을 봐야 하는 일" --> D["화면과 버튼 위치를<br/>AI에 전달"]
    D --> E["클릭 · 입력 · 열기"]
    E --> F{"잘 됐나?"}
    F -- "아직" --> D
    F -- "예" --> G["짧은 답"]
```

빠른 이유는 이렇습니다.

- **미리 봅니다.** 말하거나 입력하는 동안 화면을 먼저 읽어 둡니다.
- **AI를 계속 연결해 둡니다.** 부탁할 때마다 새로 켜지 않습니다.
- **바뀐 것만 보냅니다.** 그대로인 화면이나 버튼 목록은 다시 보내지 않아 토큰도 아낍니다.
- **여러 단계를 한 번에 계획합니다.** 주문서 한 장을 통째로 계획하고 차례로 실행합니다.
- **작은 변화도 알아챕니다.** 버튼 하나만 바뀌어도 클릭이 됐다는 것을 압니다.

보내기, 삭제, 결제처럼 되돌릴 수 없는 일은 말이 끝날 때까지 기다립니다.

## 맥에서 쓰고 싶다면

**아직 맥에서는 실행되지 않습니다.** 화면 보기, 마우스 조작, 위젯 창이 Windows 기능을 쓰기 때문입니다. 하지만 맥용으로 옮길 수는 있습니다. 계획을 세우는 부분, AI 연결, 기억, 위젯 화면 대부분은 Windows와 관계가 없습니다. Claude Code나 Codex 같은 AI 코딩 도우미를 쓰신다면 이렇게 시작해 보세요.

1. **소스를 내려받습니다.** 내 저장소로 두고 싶으면 먼저 *Fork*를 누르세요.

   ```bash
   git clone https://github.com/lsszz2100/barohae.git
   cd barohae
   ```

2. **그 폴더에서 AI 코딩 도우미를 열고** 아래 내용을 그대로 붙여넣습니다.

   ```text
   이 Windows 앱을 macOS에서도 쓸 수 있게 옮겨줘. Windows 버전은 그대로 작동해야 하고, 켤 때 운영체제를 구분해줘.
   Windows 전용 부분만 바꿔줘:
   - src/barohae/engine/capture (backends.py, displays_win.py): ScreenCaptureKit이나 Quartz로 화면 캡처
   - src/barohae/engine/act (windows.py, interrupt_win.py): Quartz 이벤트로 마우스와 키보드
   - src/barohae/elements.py: 손쉬운 사용(Accessibility) API로 버튼 이름과 위치 읽기
   - src/barohae/desktop.py, pointer.py: AppKit으로 위젯 창, 앞에 있는 창, 빛나는 화살표
   - src/barohae/apps.py: 설치된 앱 찾기와 열기
   - src/barohae/settings.py: API 키를 DPAPI 대신 키체인에 저장
   - src/barohae/cli_ai.py, connections.py: AI 프로그램 켜고 끄기, 로그인
   - Barohae.vbs, setup.bat: macOS용 실행 스크립트
   ctypes, winreg, WINDOWS, sys.platform을 쓰는 다른 곳도 찾아줘.
   조금씩 바꾸고 그때마다 테스트를 돌리고, 클릭은 빈 창에서 먼저 시험해줘.
   ```

3. **맥에서 권한을 허용합니다.** *시스템 설정 → 개인정보 보호 및 보안*의 *손쉬운 사용*과 *화면 기록*입니다.

몇 번은 시험하고 고쳐야 합니다. 아직 끝까지 옮겨 본 사람은 없습니다. 성공하셨다면 풀 리퀘스트로 나눠 주세요. 많은 맥 사용자에게 큰 도움이 됩니다.

## 내 것으로 바꾸기

바로해는 **MIT 라이선스** 오픈소스입니다. 개인이든 회사든 **마음대로 쓰고, 고치고, 나누고, 판매해도 됩니다.** `LICENSE`와 `THIRD_PARTY_NOTICES.md` 파일만 함께 두시면 됩니다.

| 하고 싶은 일 | 볼 파일 |
|---|---|
| 색, 글, 배치 바꾸기 | `src/barohae/ui/widget.html` |
| 즉시 명령 추가하기 | `src/barohae/instant.py` |
| AI의 행동 방식 바꾸기 | `src/barohae/rules.py` |
| 사이트나 앱 이름 추가하기 | `src/barohae/instant.py`, `apps.py` |
| 언어 추가하기 | `src/barohae/ui/widget.html`의 `TEXT`, `src/barohae/lang.py`, `instant_en.py`, `routines_en.py` |

<details>
<summary><b>개발자용</b></summary>
<br>

```powershell
.venv\Scripts\python -m pip install -e .[dev]
.venv\Scripts\python -m pytest
.venv\Scripts\ruff check .
```

| 경로 | 내용 |
|---|---|
| `src/barohae/ui` | 위젯 |
| `src/barohae/server.py`, `tasks.py` | 로컬 서버와 작업 관리 |
| `src/barohae/runner.py`, `planner.py`, `executor.py` | 작업 실행, 다음 단계 판단, 조작 |
| `src/barohae/pointer.py` | 빛나는 화살표 |
| `src/barohae/engine` | 화면 캡처, 계획, 입력 |

자동 테스트 1,000여 개는 내 마우스, 키보드, 계정을 건드리지 않습니다.

</details>

## 안전과 개인정보

> [!WARNING]
> **기본 설정은 묻지 않고 실행합니다.** 중요한 계정이 열려 있을 때는 설정의 "보내기·삭제 전에 물어보기"를 켜 주세요. 화면에 있는 글이 AI를 속이려 할 수 있습니다.

- **내 화면:** 작업하는 동안 화면 이미지가 선택한 AI 회사로만 전송됩니다. 음성은 브라우저의 음성 인식 서비스가 처리합니다.
- **무료 Gemini 키:** 보낸 내용을 Google이 제품 개선에 쓸 수 있습니다. 비밀스러운 내용이 보일 때는 쓰지 마세요.
- **내 API 키:** Windows 계정으로 암호화(DPAPI)해 이 PC에만 둡니다.
- **내 PC에서만:** 서버는 `127.0.0.1`에서만 열립니다. 다른 웹사이트의 요청과, 내 Windows 계정만 읽을 수 있는 키가 없는 요청은 거부합니다.
- **기록 없음:** 작업 기록은 남기지 않습니다. 문제를 찾을 때만 `BAROHAE_LOG=1`로 켭니다.

**바로 멈추려면** 빨간 버튼을 누르거나, "멈춰"라고 말하거나, `Esc`를 두 번 누르세요.

## 자주 묻는 질문

<details>
<summary><b>검은 명령 창이 떠요.</b></summary>
<br>
<code>barohae.bat</code>으로 켜셨을 겁니다. <code>Barohae.vbs</code>나 바탕 화면 아이콘으로 켜면 위젯만 열립니다. 명령 창은 처음 설치할 때만 필요합니다. Claude나 GPT에 웹으로 로그인하는 동안에는 작업 표시줄에 최소화된 창이 잠시 있을 수 있습니다.
</details>

<details>
<summary><b>돈이 드나요?</b></summary>
<br>
바로해는 무료입니다. AI 사용료나 한도는 각 회사의 요금제와 키에 따릅니다. 즉시 명령은 AI를 쓰지 않습니다.
</details>

<details>
<summary><b>작업하는 동안 PC를 써도 되나요?</b></summary>
<br>
마우스를 움직이거나 화면을 보는 것은 괜찮습니다. 다만 Windows에는 진짜 마우스와 키보드가 하나뿐이라, 같은 순간에 다른 창에 글을 쓰면 섞일 수 있습니다.
</details>

<details>
<summary><b>사용 한도가 찼다고 나와요.</b></summary>
<br>
AI 회사가 정한 한도입니다. 설정에서 다른 AI나 모델로 바꾸면 하던 이야기를 이어 갈 수 있습니다.
</details>

## 라이선스

[MIT](LICENSE). 포함된 코드의 고지는 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)에 있습니다.
