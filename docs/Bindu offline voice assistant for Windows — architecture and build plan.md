# Bindu: offline voice assistant for Windows — architecture and build plan

Dec 19, 2026 · @varuna

## Overview

Bindu is a background Windows program. It waits for its wake word (“Jarvis” by default, changeable to “Bindu”), turns the spoken command into text, has a small local LLM turn that text into a plan of steps, and carries the steps out. It never speaks back. Everything runs on the laptop, so it works offline and no voice leaves the machine.

**Goals**

- Hands-free control of everyday tasks: open apps, flip pages, scroll, type, search, media and volume.
- Understand natural, multi-step instructions (“open notepad, type my shopping list and save it”), not only fixed phrases.
- Fully offline and private by default.
- About 3–7 seconds from the end of a sentence to the action. Common commands are instant.
- Safe: Bindu can only do what its ability list allows, and risky actions wait for confirmation.

**Out of scope for version 1:** spoken replies, reading the screen, controlling admin windows, phone or cloud sync.

**Target laptop**

| Item | Value |
| --- | --- |
| Processor | AMD Ryzen 5 7530U (6 cores, 12 threads) |
| Graphics | Integrated Radeon (no separate graphics card), so models run on the processor |
| RAM | 16 GB (13.8 GB usable) |
| OS | Windows 10 or 11, 64-bit |
| Budget for Bindu | about 4–5 GB RAM while running |

## System architecture

Bindu is one Python program made of nine small parts that pass messages through a shared queue. The LLM runs in a separate local app, Ollama, which Bindu calls over 127.0.0.1.

*Diagram: The LLM only proposes a plan; Bindu checks it before anything runs (Bindu architecture · 9 parts in one process, plus Ollama)*

Audio flows across the top row and becomes text. The Router sends it either straight to the Planner (fast path) or through Ollama first. Only a plan that passes the Planner’s checks reaches the Executor, which acts on Windows through the allowed abilities.

## Runtime pipeline

One command passes through eight steps. Only step 5 (the LLM) is slow, and the fast path skips it.

1. **Listen.** The audio thread reads 80 ms microphone frames (16 kHz, mono) into a ring buffer that holds the last 2 seconds.
2. **Wake.** The wake-word model scores each frame. Above the threshold (start at 0.5), Bindu plays a short beep and starts recording. Nothing is kept before this point.
3. **Record.** Voice activity detection (VAD) records until 700 ms of silence, with a hard limit of 8 seconds.
4. **Transcribe.** faster-whisper turns the audio into text, e.g. `open notepad and type milk eggs bread`.
5. **Route.**
   - **Fast path:** if the text exactly matches a phrase in `commands.yaml` (“next page”, “volume up”), it becomes a one-step plan immediately.
   - **LLM path:** otherwise the text goes to the local LLM through Ollama, together with the ability list. The LLM returns a plan as JSON (schema in the API section).
6. **Validate.** The planner checks each step: the ability exists, the arguments match its schema, and the plan has at most 8 steps. An invalid plan is retried once, then dropped with an error beep.
7. **Confirm.** If any step is marked risky, Bindu shows a toast with the plan and waits up to 10 seconds for Enter (go) or Esc (cancel).
8. **Execute.** The executor runs the steps in order, with a 300 ms pause between them by default. It stops at the first failure. Saying “Jarvis stop” or pressing the panic hotkey cancels the rest.

After every command, Bindu writes one line to the log: the text heard, the plan, each result and the timing.

## Features

Version 1 is the smallest useful assistant. Everything else waits until it runs reliably for a week.

| Feature | What it does | Version |
| --- | --- | --- |
| Wake word | Listens for “Bindu” offline; can be changed to a custom “Bindu” model | 1 |
| Offline speech-to-text | faster-whisper base, English (India) | 1 |
| Fast commands | Fixed phrases from `commands.yaml`, no LLM, instant | 1 |
| Natural multi-step commands | Local LLM turns a sentence into a plan of up to 8 steps | 1 |
| Abilities | Open app or website, web search, press keys, type text, scroll, volume and media, window control, wait | 1 |
| Confirmation for risky steps | Toast plus Enter/Esc before shutdown, deleting or closing unsaved work | 1 |
| Stop | “Jarvis stop” or a panic hotkey (Ctrl+Alt+J) | 1 |
| Tray icon | Shows status (listening, thinking, paused); pause, resume, open log, quit | 1 |
| Auto-start | Runs at login through Task Scheduler | 1 |
| Log | One line per command, kept for 7 days | 1 |
| File abilities | Create, move and rename files inside allowed folders only | 2 |
| Custom wake word “Bindu” | Trained openWakeWord or Porcupine model | 2 |
| Routines | One phrase runs a saved list of steps (“start my class” opens slides and notes) | 2 |
| Hindi and mixed-language commands | Whisper multilingual model | 3 |
| Screen understanding | Screenshots so the LLM can find buttons in apps without shortcuts | 3 |

## Tech stack and resource budget

Everything is free and runs on the processor. Bindu needs about 4–5 GB of RAM in total, which leaves 8–9 GB for Windows and other apps.

| Layer | Choice | Why | RAM |
| --- | --- | --- | --- |
| Language | Python 3.11 (64-bit) | Best libraries for audio, AI and automation | — |
| Microphone input | `sounddevice` | Simple, reliable on Windows | small |
| Wake word | openWakeWord (offline, free); Porcupine as an alternative | Ready-made “hey jarvis” model, low CPU | < 100 MB |
| Voice activity detection | Silero VAD (or webrtcvad) | Knows when you stop speaking | small |
| Speech-to-text | `faster-whisper`, model `base.en` or `base`, int8 | Fast on CPU, good accuracy | 0.5–1 GB |
| LLM runtime | Ollama for Windows | Runs and keeps models loaded, local HTTP API, tool calling | — |
| LLM | A 3–4B model with tool calling (we will use Qwen 4B), Q4 | Fits RAM, 2–5 s per plan | 2.5–3.5 GB |
| Keyboard and mouse actions | `pyautogui` (or `pynput`) | Key presses, typing, scrolling | small |
| Windows control | `pywinauto`, `pycaw` (volume), `os.startfile` | Windows, volume, launching apps | small |
| Validation | `pydantic` | Checks every LLM plan against the schemas | small |
| Config | YAML files (`pyyaml`) | Editable by hand | — |
| Tray icon and toasts | `pystray`, `win11toast` | Status, pause, confirmations | small |
| Packaging | PyInstaller | Turns the project into `Bindu.exe` | — |
| Tests | `pytest` | Planner and executor tests without a microphone | — |

Check the newest small tool-calling models in the Ollama library when you reach Phase 4. They change every few months.

## API and data schemas

Five contracts hold Bindu together: the ability definition, the request to Ollama, the plan the LLM returns, the result of running it, and the config. Each one is a pydantic model in code, so a bad value is caught before anything happens on screen.

### 1. Ability definition (registry)

Each ability is a Python function plus this description. The description is what the LLM reads.

```json
{
  "name": "open_app",
  "description": "Open a desktop application by its friendly name.",
  "risk": "safe",
  "parameters": {
    "type": "object",
    "properties": {
      "name": { "type": "string", "enum": ["notepad", "calculator", "chrome", "word", "excel", "powerpoint", "explorer"] }
    },
    "required": ["name"]
  }
}
```

`risk` is `safe`, `confirm` (ask first) or `blocked` (never offered to the LLM).

**Version 1 abilities**

| Ability | Arguments | Risk |
| --- | --- | --- |
| `open_app` | name (from `apps.yaml`) | safe |
| `open_url` | site (from `sites.yaml`) | safe |
| `web_search` | query, engine (google or youtube) | safe |
| `press_keys` | keys (list, e.g. \[“ctrl”, “s”\]) | safe |
| `type_text` | text (max 500 characters) | safe |
| `scroll` | direction, amount (1–20) | safe |
| `media` | action (play\_pause, next, previous, mute) | safe |
| `set_volume` | level (0–100) or change (−50 to +50) | safe |
| `window` | action (minimize, maximize, close, switch, show\_desktop) | close = confirm |
| `wait` | seconds (0.2–5) | safe |
| `system` | action (lock, sleep, shutdown, restart) | lock = safe, others confirm |

### 2. Request to the LLM (Ollama local API)

Bindu calls `POST http://127.0.0.1:11434/api/chat`. It uses structured output (`format`), so the model must answer with a plan in exactly this shape.

```json
{
  "model": "qwen3:4b",
  "stream": false,
  "keep_alive": "60m",
  "options": { "temperature": 0, "num_ctx": 4096 },
  "format": { "$ref": "Plan schema below" },
  "messages": [
    { "role": "system", "content": "You control a Windows laptop. Turn the user's command into steps using ONLY these abilities: <ability list>. Return JSON only. If the command is unclear or impossible, return an empty steps list and a reason." },
    { "role": "user", "content": "open notepad and type milk eggs bread" }
  ]
}
```

`keep_alive` keeps the model in memory between commands. `temperature: 0` makes plans repeatable. The model name is an example; set it in `config.yaml`.

### 3. Plan (LLM output)

```json
{
  "steps": [
    { "ability": "open_app", "args": { "name": "notepad" } },
    { "ability": "wait", "args": { "seconds": 1 } },
    { "ability": "type_text", "args": { "text": "milk, eggs, bread" } }
  ],
  "reason": ""
}
```

Rules checked in the Validate step: 0–8 steps; every `ability` is in the registry and not blocked; `args` match that ability’s `parameters`; an empty plan must have a `reason`.

### 4. Command result (log line)

```json
{
  "id": "2026-12-19T10:42:07.118",
  "heard": "open notepad and type milk eggs bread",
  "route": "llm",
  "plan": { "steps": ["..."] },
  "confirmed": null,
  "results": [
    { "step": 0, "ability": "open_app", "ok": true, "ms": 412 },
    { "step": 1, "ability": "wait", "ok": true, "ms": 1000 },
    { "step": 2, "ability": "type_text", "ok": true, "ms": 380 }
  ],
  "timing_ms": { "stt": 1240, "llm": 2860, "exec": 1792 },
  "status": "done"
}
```

`status` is `done`, `failed`, `cancelled`, `rejected` (invalid plan) or `not_understood`. Log files are JSON Lines in `%LOCALAPPDATA%\Bindu\logs`.

### 5. Config (`config.yaml`)

```yaml
wake_word:
  engine: openwakeword        # or porcupine
  model: hey_jarvis
  threshold: 0.5
audio:
  device: default
  silence_ms: 700
  max_record_s: 8
stt:
  model: base.en
  language: en
llm:
  host: http://127.0.0.1:11434
  model: qwen3:4b
  timeout_s: 15
  max_steps: 8
executor:
  step_delay_ms: 300
  confirm_timeout_s: 10
hotkeys:
  panic: ctrl+alt+j
  push_to_talk: ctrl+alt+space
privacy:
  keep_audio: false
  log_days: 7
```

### Internal events

The parts talk through one in-process queue. Each message is `{ "type": ..., "at": <time>, "data": {...} }`, with these types: `wake`, `utterance` (audio), `transcript` (text), `plan`, `confirm_request`, `confirm_response`, `step_result`, `command_done`, `state` (listening, thinking, acting, paused) and `error`. The tray icon listens to `state` to change colour.

## Safety model

The LLM never touches the computer directly. It can only propose a plan, and the planner and executor decide what actually runs.

- **Allow-list only.** No shell, no PowerShell, no arbitrary file paths. Apps and websites come from `apps.yaml` and `sites.yaml`. Anything not on a list is rejected.
- **Schema checks.** Every step is validated against its ability’s parameters before anything runs (lengths, ranges, enums).
- **Confirmation for risky steps.** Shutdown, restart, sleep, closing windows and, later, any file change wait for Enter. No answer within 10 seconds means cancel.
- **Limits.** At most 8 steps per command and 500 characters per `type_text`. The LLM times out after 15 seconds.
- **Stop at any time.** “Jarvis stop” or the Ctrl+Alt+J panic hotkey cancels the remaining steps. pyautogui’s fail-safe (moving the mouse to a screen corner) stays on.
- **Runs as a normal user.** Never as administrator. Windows then stops Bindu from typing into admin windows and UAC prompts, which is the behaviour you want.
- **Local only.** Ollama listens on 127.0.0.1, so nothing else on the network can reach it. Audio is never written to disk unless you set `keep_audio: true`.
- **Wrong wake-ups.** If false triggers happen, raise the threshold. A command that isn’t understood does nothing and plays an error beep. Bindu never guesses.

## Windows permissions and setup

Bindu needs microphone access and a start-at-login task. It does not need administrator rights, developer mode or any registry changes.

| Setting | Where | Value | Why |
| --- | --- | --- | --- |
| Microphone access | Settings → Privacy & security → Microphone | On | Master switch |
| Let desktop apps access your microphone | Same page, at the bottom | On | Python and Bindu.exe are desktop apps; without this they hear silence |
| Input device | Settings → System → Sound → Input | Your mic or headset, volume about 80% | Check that the level bar moves |
| Microphone enhancements | Same input device → Audio enhancements | Try off if wake-ups are unreliable | Some noise filters cut the start of words |
| Power mode | Settings → System → Power & battery | Best performance (on charger) | The 7530U slows down a lot on battery-saving modes |
| Notifications | Settings → System → Notifications | On for Bindu; Do Not Disturb off | Confirmation toasts must show |
| Ollama | Installer from ollama.com | Starts with Windows (its default) | The model must be ready before Bindu calls it |
| Firewall | Windows Security → Firewall | Leave on; deny if Windows asks to open a port for Ollama | Ollama only needs 127.0.0.1 |
| Start at login | Task Scheduler (see Build pipeline) | “At log on”, your user, “Run only when user is logged on” | Needs your desktop session to press keys |
| Windows Defender / SmartScreen | Windows Security → Virus & threat protection → Exclusions | Exclude only `Bindu.exe`’s folder, if flagged | Unsigned apps that simulate keys are sometimes flagged |

**Do not** turn off UAC, run Bindu as administrator or turn off Defender.

## Project structure

One folder, one module per pipeline part, and config kept separate from code so commands change without touching Python.

```
bindu/
├─ bindu/
│  ├─ main.py            # starts all parts, the event queue and the tray
│  ├─ events.py          # event types and the shared queue
│  ├─ config.py          # loads and checks the YAML files
│  ├─ audio/
│  │  ├─ mic.py          # microphone stream and ring buffer
│  │  ├─ wakeword.py     # openWakeWord / Porcupine wrapper
│  │  └─ recorder.py     # VAD, records the command
│  ├─ stt/
│  │  └─ whisper.py      # faster-whisper wrapper
│  ├─ brain/
│  │  ├─ router.py       # fast path vs LLM
│  │  ├─ llm_client.py   # Ollama /api/chat calls
│  │  ├─ prompts.py      # system prompt built from the registry
│  │  └─ planner.py      # plan schema and validation
│  ├─ abilities/
│  │  ├─ registry.py     # @ability decorator, schemas, risk levels
│  │  ├─ apps.py  keys.py  web.py  media.py  window.py  system.py
│  ├─ executor.py        # runs plans, confirmations, stop
│  ├─ ui/
│  │  ├─ tray.py         # tray icon and menu
│  │  └─ toast.py        # confirmation toasts
│  └─ log.py             # JSON Lines command log
├─ config/
│  ├─ config.yaml  apps.yaml  sites.yaml  commands.yaml
├─ assets/               # icons, beep sounds, wake-word models
├─ tests/
│  ├─ test_planner.py  test_executor.py  test_router.py
│  └─ commands_golden.yaml   # sentence → expected plan
├─ scripts/
│  ├─ build.bat  install_task.bat
├─ requirements.txt
└─ README.md
```

At runtime Bindu keeps its own files in `%LOCALAPPDATA%\Bindu\` (logs, a user copy of the config), never in Program Files.

## Step-by-step implementation

There are eight phases. Each one ends with something you can run and test, and voice comes after the logic works with typed input. At a few hours a week, version 1 takes about 4–6 weeks.

### Phase 0 — Set up the machine

- [x] Install Python 3.11 64-bit (tick “Add to PATH”), Git and VS Code.
- [x] Create the `bindu` folder and a virtual environment (`python -m venv .venv`).
- [ ] Install Ollama, pull a 3–4B model and chat with it in the terminal.
- [ ] Apply the Windows settings above and check the microphone level.

**Done when** `ollama run <model>` answers in a few seconds and the mic level moves.

### Phase 1 — Abilities and executor (typed plans, no AI)

- [ ] Write `registry.py` and the version 1 abilities.
- [ ] Write `executor.py`: run a plan step by step, delay, stop on failure, panic hotkey.
- [ ] Add a small console: type a plan as JSON and watch it run.

**Done when** a hand-written plan opens Notepad and types a line.

### Phase 2 — Fast path (typed text)

- [ ] `commands.yaml` and `router.py`: exact phrases become one-step plans.

**Done when** typing “next page” in the console flips a PDF page.

### Phase 3 — LLM planner (typed text)

- [ ] `llm_client.py` calls Ollama with the plan schema.
- [ ] `prompts.py` builds the system prompt from the registry.
- [ ] `planner.py` validates, retries once and rejects bad plans.
- [ ] Write 30 test sentences with their expected plans in `commands_golden.yaml`.

**Done when** at least 27 of the 30 test sentences produce the right plan, each in under 5 seconds.

### Phase 4 — Speech-to-text (push-to-talk)

- [ ] `mic.py`, `recorder.py` with VAD, `whisper.py`.
- [ ] Hold Ctrl+Alt+Space, speak and release; the text goes into the router.

**Done when** 9 of 10 spoken test commands are transcribed correctly in your normal room.

### Phase 5 — Wake word

- [ ] `wakeword.py` with the ready-made “hey jarvis” model.
- [ ] Tune the threshold: say it 20 times (aim for 18+ wake-ups), then leave it on for an hour of normal talk or video (aim for 0–1 false wake-ups).

**Done when** both targets are met.

### Phase 6 — Safety and user interface

- [ ] Risk levels, confirmation toast, “stop” phrase.
- [ ] Tray icon with states, pause and quit; beep sounds.
- [ ] Command log with 7-day cleanup.

**Done when** “shut down the laptop” asks for confirmation and Esc cancels it.

### Phase 7 — Background app

- [ ] Package with PyInstaller, install the Task Scheduler task (Build pipeline section).
- [ ] Use it daily for a week and fix what annoys you.

**Done when** Bindu starts by itself after a restart and runs for a full day without crashing.

Later versions add file abilities, routines, a custom “Bindu” wake word, Hindi, and screen understanding, in that order.

## Build, packaging and startup pipeline

You run from source while building, package into a folder with `Bindu.exe` when it’s stable, and let Task Scheduler start it at login. The LLM model and Ollama stay outside the package.

**Build steps (`scripts/build.bat`)**

1. Activate the virtual environment and install pinned versions from `requirements.txt`.
2. Run `pytest`. Stop if any test fails.
3. Run PyInstaller in one-folder mode (faster start-up and fewer antivirus flags than one-file), windowed (no console), with the icon. Include `config/`, `assets/` and the wake-word and Whisper model files.
4. Output goes to `dist/Bindu/Bindu.exe`. Copy it to `%LOCALAPPDATA%\Programs\Bindu\`.
5. Zip the folder with a version number (`Bindu-0.1.0.zip`) as a backup you can roll back to.

**What is not inside the package**

- Ollama and the LLM model (Ollama manages them; Bindu only calls `127.0.0.1:11434`).
- Your personal config and logs (they live in `%LOCALAPPDATA%\Bindu\`, so a rebuild never overwrites them).

**Start at login (`scripts/install_task.bat`)**

Create a Task Scheduler task named “Bindu” with these settings:

- Trigger: at log on of your user, with a 30-second delay (lets Ollama and audio start first).
- Action: start `Bindu.exe`.
- Run only when the user is logged on; do **not** tick “Run with highest privileges”.
- Settings: if the task fails, restart every 1 minute, up to 3 times; don’t stop it after 3 days.
- Conditions: untick “Start only if on AC power” if you want it on battery.

**Start-up check inside Bindu**

On launch Bindu checks that the microphone opens, Ollama answers and the model is loaded (it sends a tiny warm-up request so the first real command isn’t slow). If something fails, the tray icon turns red and the log says why.

**Updating**

Change code → run tests → build → quit Bindu from the tray → replace the folder → start it again. Use Git with one commit per working change so you can always go back.

## Testing and troubleshooting

Most bugs can be tested without a microphone: feed text into the router and check the plan, and feed plans into the executor in “dry run” mode, where it logs actions instead of doing them.

**Tests**

- **Planner golden set:** 30+ sentences in `commands_golden.yaml` with their expected plans. Run them after every prompt or model change; the score must not drop.
- **Validator tests:** bad plans (unknown ability, text too long, 12 steps, a blocked ability) must all be rejected.
- **Executor dry run:** every ability runs in dry-run mode without errors.
- **Voice test sheet:** 10 spoken commands, run in a quiet room and with a fan on. Record how many are transcribed correctly.
- **Wake-word test:** 20 deliberate wake-ups and one hour of background talk, as in Phase 5.

**Common problems**

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| Never wakes up | Desktop apps blocked from the mic, or the wrong input device | Check both microphone settings and the device in `config.yaml` |
| Wakes up randomly | Threshold too low, or videos playing | Raise the threshold to 0.6–0.7; pause Bindu from the tray during videos |
| First command very slow | The model was unloaded from memory | Keep `keep_alive` at 60m and the start-up warm-up request |
| Every LLM command takes 8+ seconds | Laptop on battery saver, or a model that is too big | Plug in, set Best performance, try a smaller model |
| Wrong or odd plans | Vague ability descriptions, or too many abilities | Shorten and sharpen the descriptions; add examples to the system prompt |
| Keys go to the wrong window | Focus changed before the step ran | Add a `wait` after `open_app`; bring the target window to the front first |
| Nothing happens in Task Manager or settings dialogs | Those windows run as admin | Expected; Bindu runs as a normal user on purpose |
| Defender quarantines Bindu.exe | Unsigned app that simulates keys | Restore it and add a folder exclusion for that folder only |
