<div align="center">

<img src="docs/banner.svg" alt="Barohae: say it, it is already happening (illustration)" width="100%">

<br>

![Windows 10 | 11](https://img.shields.io/badge/Windows-10%20%7C%2011-6ea8ff?style=flat-square)
![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-a07bff?style=flat-square)
![Claude | GPT | Gemini](https://img.shields.io/badge/AI-Claude%20%7C%20GPT%20%7C%20Gemini-ff9ec7?style=flat-square)
[![License: MIT](https://img.shields.io/badge/License-MIT-5ee7df?style=flat-square)](LICENSE)

**English** · [한국어](README.ko.md)

[See it work](#see-it-work) · [How fast is it?](#how-fast-is-it) · [Get started](#get-started) · [Things to ask](#things-to-ask) · [Mac](#using-a-mac) · [Make it yours](#make-it-yours) · [FAQ](#faq)

</div>

**Tell your PC what you want. Barohae does the clicking.**

Barohae (바로해, Korean for *"do it right away"*) is a small widget that floats on top of your Windows desktop. Say or type a request, and it looks at the screen, moves its own pointer, clicks, types and tells you when it is done. You bring the AI you already use: **Claude, GPT or Gemini**.

## See it work

> *"Order a Matcha Latte and a Lemon Cake for Alex, email alex@example.com, pick up at 12:30"*

<img src="docs/demo-en.gif" alt="Barohae adds two items, fills in a name and an email, picks a time and places the order" width="100%">

One sentence, two items, a form and a pick-up time: **7 seconds**, at real speed. Nobody touched the mouse.

<details>
<summary>How this was recorded</summary>
<br>

A real run with Claude Sonnet 5.6 in an empty test browser, not a mock-up. The AI saw only the page, and every click and key press is its own. The page, the widget and the pointer were captured live and put together into one picture. The shop and the customer are made up, so no personal data is shown.

</details>

<table>
<tr>
<td width="50%" align="center"><img src="docs/widget-working.png" alt="The widget while it works" width="320"><br><sub><b>While it works</b>, you see each step and can stop it at any time.</sub></td>
<td width="50%" align="center"><img src="docs/widget-answer.png" alt="The widget with a finished answer" width="320"><br><sub><b>When it is done</b>, it says what happened. Longer answers unfold downwards.</sub></td>
</tr>
</table>

## Why you may like it

| | |
|---|---|
| ⚡ **It starts while you are still talking** | Say *"open Google and go to Reddit"* and Google is already opening while you say the rest. |
| 🚀 **Simple things need no AI** | Opening sites and apps, tabs, scrolling and volume are handled on your PC, instantly and for free. |
| 🎯 **It clicks what it means to click** | It reads the real position of buttons and links as well as looking at the picture. |
| 🖱️ **It has its own pointer** | A glowing arrow shows every step. Your mouse is borrowed only for the moment of a click, then put back. |
| 🧠 **It remembers** | "Do that again", "not that one, the other one": earlier requests stay known until you quit, even if you switch AI. |
| 🔁 **It learns routines** | Ask it to register what you just did, then start it by name whenever you like. |
| ⏱️ **It keeps time** | "Keep scrolling for 30 seconds" really lasts 30 seconds. |
| 🛠️ **It does not give up at once** | It looks a second and a third time and tries another way before it tells you that something cannot be done. |

## How fast is it?

We timed the same three jobs with each AI on an ordinary Windows 10 PC. Times are in seconds, from sending the request to the final answer; the first number is when something first happened.

| AI (model) | Answer a question about the page | Click one button | Fill in and send the whole order |
|---|:---:|:---:|:---:|
| **Claude** (Sonnet 5.6, web sign-in) | 1.2 → **1.5** | 1.1 → **3.7** | 1.9 → **7.9** |
| **GPT** (6.1 terra, web sign-in) | 1.2 → **1.4** | 1.3 → **4.5** | 1.4 → **8.3** |
| **Gemini** (3.1 Flash-Lite, free key) 🏆 *fastest Gemini* | 2.0 → **2.1** | 1.8 → **2.6** | 1.7 → **6.1** |
| **Gemini** (3.5 Flash-Lite, free key) | 4.8 → **4.9** | 3.3 → **3.9** | 1.4 → **9.8** |
| **No AI needed** ("open YouTube") | – | – | handed to Windows in about **0.001** |

<sub>Middle value of 3 runs each, December 2026, typed requests. Every order and every click was correct; Gemini 3.1 Flash-Lite got one of its three answers wrong. When you speak, add the short pause that tells Barohae you have finished: about 0.5 s for a clear step, 1.2 s after a finished sentence. Your network, your plan and the load on your PC change these numbers.</sub>

<details>
<summary><b>Which Gemini is the fastest?</b> We compared ten models with a free key</summary>
<br>

| Model | Shortest possible reply | On real tasks |
|---|:---:|---|
| 🏆 **3.1 Flash-Lite** | **0.9 s** | Fastest, 8 of 9 correct |
| **3.5 Flash-Lite** | 1.8 s | A little slower, 9 of 9 correct |
| **4 Hydrogen** | 3.7 s | Question 9.2 s, click 5.3 s (one run each, both correct); a free key allows 20 requests a day |
| **4 Helium** | 4.5 to 17.5 s | About 28 s for a question or a click; the whole order did not finish in 40 s |
| 3.5 Flash, 3.6 Flash | 11 to 12 s, or none within 30 s | Not tried |
| 3.7 Flash, 3.8 Flash | Overloaded, or none within 30 s | 3.8 Flash: no answer within 40 s |
| 4 Carbon, 4 Neon | Refused: over the free limit | Not tried |

<sub>One evening in December 2026, one or two requests per model for the short reply. Times varied a lot from one request to the next, and we did not try a paid key. The model list in the settings shows what your own key offers.</sub>

</details>

**Which one should I choose?** Claude Sonnet and GPT were both quick and got everything right in our runs. With a free Gemini key, take Flash-Lite: 3.1 for speed, 3.5 for accuracy. You can switch at any time without losing the conversation.

## Get started

**You need** Windows 10 or 11, [Python 3.11 or newer](https://www.python.org/downloads/) and a Claude, GPT or Gemini account.

1. **Download** this repository (green **Code** button → *Download ZIP*) and unpack it.
2. **Double-click `Barohae.vbs`.** The first time, a window shows the installation. After that the widget opens by itself, with no console window.
3. **Press the sliders icon**, choose your AI and connect it.

Prefer an icon on the desktop and in the Start menu? Run `setup.bat` once.

### Connect your AI

There are two ways, and both are checked for real before they are saved:

- **Sign in on the web.** Your browser opens, you sign in, done. This uses the vendor's own program, which must be installed.
- **Paste an API key.** It is encrypted for your Windows account and never shown again.

Then pick any model your account offers.

| AI | Program for web sign-in | API key |
|---|---|---|
| Claude | Claude Code | [console.anthropic.com](https://console.anthropic.com) |
| GPT | Codex CLI | [platform.openai.com](https://platform.openai.com) |
| Gemini | Gemini CLI | [aistudio.google.com](https://aistudio.google.com) (free keys work) |

<sub>Check each provider's terms before you use a subscription sign-in with another program. If in doubt, use an API key.</sub>

<div align="center">
<img src="docs/settings.png" alt="The settings: language, AI, web sign-in or API key, and model" width="300">
<br>
<sub>Everything is set in one small panel, in English or Korean.</sub>
</div>

## Things to ask

Use your own words. Barohae goes by what you mean, not by fixed commands.

| You say | What happens |
|---|---|
| *"What is the cheapest item on this page?"* | Reads the screen and answers |
| *"Add a Cold Brew to the order"* | Finds the right button and clicks it |
| *"Look up the Eiffel Tower and tell me how tall it is"* | Opens the article, reads it and answers |
| *"Open Notepad and write a short thank-you note"* | Starts the app and types |
| *"Scroll down slowly for 30 seconds"* | Keeps going for the full 30 seconds |
| *"Do the same for the next one"* | Uses what it remembers from before |
| *"Save this as my morning routine"* | Remembers what you just did under that name |
| *"Run my morning routine"* | Does it again |
| *"Stop"* · *"Stop listening"* · *"Quit Barohae"* | Stops the task · the microphone · the program |

> [!NOTE]
> **English and Korean** are built in: speech, menus, spoken answers and instant commands. Barohae starts in the language of your Windows; change it at the top of the settings. You can *type* in any other language your AI understands. Would you like to add yours? See [Make it yours](#make-it-yours).

## Does it only work in a browser?

**No. It works with the programs on your Windows desktop**: Notepad, Excel, File Explorer, a chat program, any web browser. It sees the screen and uses the mouse and keyboard, as you do.

Microsoft Edge, which is part of Windows, has only one job: it draws the little widget and turns speech into text. If Edge is missing, Chrome does it. You can keep using Firefox or any other browser for everything else.

Programs that run *as administrator* are the exception: Windows does not let ordinary programs control them.

## How it works

```mermaid
flowchart LR
    A["You speak or type"] --> B{"Is a step clear?"}
    B -- "not yet" --> A
    B -- "simple" --> C["Done at once<br/>no AI"]
    B -- "needs a look" --> D["Screen and button list<br/>to your AI"]
    D --> E["Click, type, open"]
    E --> F{"Did it work?"}
    F -- "not yet" --> D
    F -- "yes" --> G["Short answer"]
```

What makes it quick:

- **It looks before you finish.** The screen is read while you are still speaking or typing.
- **The AI stays connected.** There is no new start for each request.
- **Only news is sent.** An unchanged screen or button list is not sent twice, which also saves tokens.
- **Several steps at once.** The AI may plan a whole form in one go, and Barohae carries it out step by step.
- **It notices small changes.** One changed button is enough to know that a click worked.

Steps that cannot be undone, such as sending, deleting or paying, wait until you have finished the sentence.

## Using a Mac?

**Barohae does not run on macOS yet.** Seeing the screen, moving the mouse and drawing the widget use Windows functions. A Mac version is possible, though, because the planning, the AI connections, the memory and most of the widget page do not depend on Windows. If you are comfortable with an AI coding assistant such as Claude Code or Codex, you can start one yourself:

1. **Get the source** (or press *Fork* first, to keep your own copy):

   ```bash
   git clone https://github.com/lsszz2100/barohae.git
   cd barohae
   ```

2. **Open your coding assistant in that folder** and give it this request:

   ```text
   Port this Windows app to macOS. Keep the Windows version working and choose the platform at start-up.
   Replace only the Windows parts:
   - src/barohae/engine/capture (backends.py, displays_win.py): take screenshots with ScreenCaptureKit or Quartz
   - src/barohae/engine/act (windows.py, interrupt_win.py): mouse and keyboard through Quartz events
   - src/barohae/elements.py: names and positions of buttons through the Accessibility API
   - src/barohae/desktop.py, pointer.py: the widget window, the front window and the glowing arrow through AppKit
   - src/barohae/apps.py: find and open installed apps
   - src/barohae/settings.py: keep API keys in the Keychain instead of DPAPI
   - src/barohae/cli_ai.py, connections.py: starting and stopping the AI programs, and the sign-in
   - Barohae.vbs, setup.bat: a start script for macOS
   Also look for other uses of ctypes, winreg, WINDOWS and sys.platform.
   Work in small steps, run the tests after each one, and test clicks in an empty window first.
   ```

3. **Allow it in macOS** when asked: *System Settings → Privacy & Security → Accessibility* and *Screen Recording*.

Expect some rounds of testing and fixing; nobody has finished this port yet. If yours works, a pull request would make many Mac users happy.

## Make it yours

Barohae is open source under the **MIT license**. You may **use it, change it, share it and even sell it**, privately or at work. Keep the `LICENSE` and `THIRD_PARTY_NOTICES.md` files with your copy; that is all it asks.

Good places to start:

| I want to… | Look at |
|---|---|
| change colours, texts or the layout | `src/barohae/ui/widget.html` |
| add an instant command | `src/barohae/instant.py` |
| change how the AI behaves | `src/barohae/rules.py` |
| add websites or app names | `src/barohae/instant.py`, `apps.py` |
| add a language | `TEXT` in `src/barohae/ui/widget.html`, `src/barohae/lang.py`, `instant_en.py`, `routines_en.py` |

<details>
<summary><b>For developers</b></summary>
<br>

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

More than 1,000 automatic tests run without touching your mouse, keyboard or accounts.

</details>

## Safety and privacy

> [!WARNING]
> **By default Barohae acts without asking first.** Turn on the last switch in the settings (*Ask before sending or deleting*) if you want to approve risky actions, especially while important accounts are open. Text on the screen can try to mislead an AI.

- **Your screen:** while a task runs, screenshots go to the AI provider you chose, and to nobody else. Speech is handled by the browser's speech service.
- **Free Gemini keys** may allow Google to use what is sent to improve its products. Do not use one with confidential things on the screen.
- **Your keys** are encrypted with your Windows account (DPAPI) and stay on this PC.
- **Your PC only:** the local server listens on `127.0.0.1` and refuses other websites, and anyone without a key that only your Windows account can read.
- **No logs** of your tasks are kept unless you set `BAROHAE_LOG=1` to track down a problem.

**To stop it at any moment**, press the red button, say *"stop"* or press `Esc` twice.

## FAQ

<details>
<summary><b>Why did a black console window appear?</b></summary>
<br>
You probably started <code>barohae.bat</code>. Use <code>Barohae.vbs</code> or the desktop icon instead; they open only the widget. A console window is needed only for the first installation. Signing in to Claude or GPT on the web may show a minimised window until you are signed in.
</details>

<details>
<summary><b>Does it cost anything?</b></summary>
<br>
Barohae is free. The AI is billed, or limited, by its provider according to your plan or key. Instant commands use no AI at all.
</details>

<details>
<summary><b>Can I keep working while it works?</b></summary>
<br>
You can move your mouse and look around. Windows has only one real mouse and keyboard, though, so typing in another window at the same moment can get in the way.
</details>

<details>
<summary><b>It says that the usage limit is reached.</b></summary>
<br>
That limit comes from the AI provider. Choose another AI or model in the settings and go on; Barohae still remembers what you were doing.
</details>

## License

[MIT](LICENSE). Notices for included code are in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
