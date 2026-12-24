<div align="center">

<img src="docs/banner.svg" alt="Barohae: say it, it is already happening (illustration)" width="100%">

<br>

![Windows 10 | 11](https://img.shields.io/badge/Windows-10%20%7C%2011-6ea8ff?style=flat-square)
![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-a07bff?style=flat-square)
[![License: MIT](https://img.shields.io/badge/License-MIT-5ee7df?style=flat-square)](LICENSE)

**English** · [한국어](README.ko.md)

</div>

**Barohae** (Korean for *"do it right away"*) is a small always-on-top widget that works your Windows PC for you. Speak or type, and it opens, clicks, types and searches, using the AI you choose.

It does not wait for you to finish. Say *"open Google and go to Naver"* and Google is opening while you are still talking.

> [!NOTE]
> Speech recognition, quick commands and the interface are currently in **Korean**.

## Highlights

| | |
|---|---|
| ⚡ **Acts while you speak** | Every settled step starts at once; the next one joins the running task. |
| 🚀 **Instant commands** | Opening sites and apps, tabs, scrolling and volume need no AI at all. |
| 🎯 **Precise clicks** | Reads the real position of buttons and links along with the screen. |
| 🖱️ **Its own pointer** | A glowing arrow shows each step. Your mouse is borrowed only for the moment of a click, then put back. |
| 🧠 **Remembers the session** | Earlier requests and results stay known until you quit, even when you switch AI. |
| 🔁 **Routines** | Saved only when you ask to register one, run only when you call it. |
| ⏱️ **Timed tasks** | "Keep scrolling for 30 seconds" really lasts 30 seconds. |
| 🛠️ **Tries again** | Looks a second and third time, then tries another way before it says that something cannot be done. |

## How it works

```mermaid
flowchart LR
    A["You speak"] --> B{"Is a step settled?"}
    B -- "not yet" --> A
    B -- "simple" --> C["Runs at once<br/>no AI"]
    B -- "needs a look" --> D["Screen + buttons<br/>to your AI"]
    D --> E["Click · type · open"]
    E --> F{"Done?"}
    F -- "no" --> D
    F -- "yes" --> G["Short answer"]
```

Steps that cannot be undone, such as sending, deleting or paying, wait until you have finished the sentence.

## Get started

You need Windows 10 or 11, [Python 3.11+](https://www.python.org/downloads/), and Microsoft Edge or Chrome.

1. Download this repository.
2. Run `setup.bat`. It adds a Barohae icon to the desktop and the Start menu.
3. Start Barohae, press the gear, and connect an AI.

### Connect an AI

Sign in on the web or paste an API key. It is saved only after a real check, and then you can pick from the models available to you.

| AI | Program needed for web sign-in | API key |
|---|---|---|
| Claude | Claude Code | [console.anthropic.com](https://console.anthropic.com) |
| GPT | Codex CLI | [platform.openai.com](https://platform.openai.com) |
| Gemini | Gemini CLI | [aistudio.google.com](https://aistudio.google.com) (free keys work) |

Check each provider's terms before you use a subscription sign-in with another program. If in doubt, use an API key.

## Things to say

| Say | What happens |
|---|---|
| "구글 열고 네이버에 접속해" | Opens Google at once, then Naver |
| "메모장 열고 안녕하세요 써줘" | Opens Notepad and types the text |
| "이 화면 30초 이상 내려줘" | Scrolls for at least 30 seconds |
| "이거 아침 루틴으로 등록해줘" | Saves what you just did as a routine |
| "아침 루틴 실행해줘" | Runs that routine |
| "멈춰" | Stops right away (or press `Esc` twice) |
| "음성 끄고 종료해" | Quits Barohae |

The pin fixes the widget where it is. Unpin it to drag it somewhere else.

## Safety and privacy

> [!WARNING]
> **By default Barohae acts without asking.** Turn on "보내기·삭제 전에 물어보기" in the settings to approve risky actions first, especially while important accounts are open. Text on the screen can try to mislead an AI.

- While a task runs, screenshots go to the AI provider you chose. Speech is handled by the browser's speech recognition service.
- Free Gemini keys may allow Google to use what is sent to improve its products.
- API keys are encrypted with your Windows account (DPAPI), stay on this PC and are never shown again.
- The local server listens only on `127.0.0.1` and refuses requests from other websites, and from anyone without a key that only your Windows account can read.
- Task logs are off. Set `BAROHAE_LOG=1` only to track down a problem.

## Development

```powershell
.venv\Scripts\python -m pip install -e .[dev]
.venv\Scripts\python -m pytest
.venv\Scripts\ruff check .
```

| Path | Contents |
|---|---|
| `src/barohae/ui` | The widget |
| `src/barohae/server.py`, `tasks.py` | Local server and task handling |
| `src/barohae/runner.py`, `planner.py`, `executor.py` | Running a task, deciding the next step, carrying it out |
| `src/barohae/pointer.py` | The glowing arrow |
| `src/barohae/engine` | Screen capture, planning and input |

## License

[MIT](LICENSE). Notices for included code are in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
