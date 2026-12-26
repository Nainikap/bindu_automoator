# Bindu

An offline voice assistant for Windows. Bindu runs in the background, waits for its wake word ("Jarvis" for now, "Bindu" later), turns what you say into text, has a small local LLM turn that text into a plan of steps, checks the plan, and carries it out. It never talks back, and nothing leaves the laptop.

> "Jarvis, open notepad, type my shopping list and save it."

The full design is in [docs/build-plan.md](docs/build-plan.md).

## How it works

```
mic → wake word → record (VAD) → faster-whisper → router ─┬─ fast path (commands.yaml) ─┐
                                                          └─ Ollama LLM → plan ─────────┤
                                                                                        ▼
                                                     planner checks the plan → confirm if risky → executor
```

- **Fast path:** fixed phrases such as "next page" or "volume up" skip the LLM and run instantly.
- **LLM path:** anything else goes to a local model through Ollama (`127.0.0.1:11434`), which returns a JSON plan of at most 8 steps.
- **On-screen pill:** saying "Jarvis" shows a small floating pill (listening, thinking, confirm, done). It is click-through and never takes focus. The × on its corner closes it at once and cancels what it was doing. Preview it with `python -m bindu --overlay-demo`.
- **Safety:** the LLM only proposes. Every step must be an allowed ability with valid arguments; sites come from an allow-list; apps outside `apps.yaml` are looked up in the Start menu; the first opening of those, misheard names, shutdown, restart, sleep and "close this window" wait for Enter. "Jarvis stop" or **Ctrl+Alt+J** cancels at any time.

## Status

| Phase | What | State |
| --- | --- | --- |
| 0 | Machine setup (Python, Ollama, mic) | in progress |
| 1 | Abilities and executor (typed plans) | done, tested in dry run; try it for real with `--console` |
| 2 | Fast path (typed text) | done, tested |
| 3 | LLM planner (typed text) | code done; golden-set score (`--golden`) waits for the model |
| 4 | Speech-to-text, push-to-talk | done, checked on synthetic speech; needs your 10-command voice test |
| 5 | Wake word | done, checked on synthetic speech; threshold tuning needs your voice |
| 6 | Safety, tray UI and on-screen pill | done |
| 7 | Packaged background app | `Bindu.exe` builds and starts; install task and a week of use to go |

## Requirements

- Windows 10 or 11, 64-bit, run as a normal user (never as administrator)
- Python 3.11, 64-bit
- [Ollama](https://ollama.com) with a small tool-calling model, e.g. `ollama pull qwen3.5:4b`
- About 1 GB of RAM while listening, plus 3–4 GB while the LLM is loaded

## Getting started

```powershell
git clone https://github.com/Nainikap/bindu_automoator.git bindu
cd bindu
py -3.11 -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt
pytest
python -m bindu --console
```

Make sure Ollama is running and the model answers first:

```powershell
ollama run qwen3.5:4b "say hi"
```

## Commands

| Command | What it does |
| --- | --- |
| `python -m bindu` | Run the assistant: tray icon, wake word, push-to-talk |
| `python -m bindu --console` | Type commands (or JSON plans) instead of speaking |
| `python -m bindu --console --dry-run` | Same, but only print what would happen |
| `python -m bindu --check` | Start-up check: microphone, models, Ollama |
| `python -m bindu --mic-test` | Show the microphone level for 10 seconds |
| `python -m bindu --listen` | Say one command and see what Whisper heard |
| `python -m bindu --wake-test` | Show wake-word scores live (for tuning the threshold) |
| `python -m bindu --download-models` | Fetch the wake-word and Whisper models for offline use |
| `python -m bindu --golden` | Score the LLM planner on the 30 golden sentences |

Using it:

- Say **"Jarvis"**, wait for the beep, then say the command. Or hold **Ctrl+Alt+Space** while you speak.
- **"Jarvis stop"** or **Ctrl+Alt+J** cancels a running command.
- Risky steps (shutdown, restart, sleep, closing a window, Alt+F4) show a notification: press **Enter** to go ahead or **Esc** to cancel. After 10 seconds with no answer, Bindu cancels.
- Beeps: one high beep = listening, low beep = not understood or failed, falling double beep = cancelled, rising double beep = waiting for confirmation.

Windows settings (microphone access for desktop apps, power mode, notifications) are listed in the build plan under *Windows permissions and setup*.

## Project layout

```
bindu/            the Python package, one module per pipeline part
  audio/          microphone, wake word, VAD recorder
  stt/            faster-whisper wrapper
  brain/          router, Ollama client, prompts, plan validation
  abilities/      everything Bindu is allowed to do (registry + abilities)
  ui/             tray icon, on-screen pill, global hotkeys, confirmations, beeps
  executor.py     runs plans, confirmations, stop
  app.py          wires everything together (threads, start-up check)
config/           config.yaml, apps.yaml, sites.yaml, commands.yaml
assets/           icons, beep sounds, wake-word models
tests/            pytest suite and the golden sentence → plan set
scripts/          build.bat (PyInstaller) and install_task.bat (start at login)
docs/             architecture and build plan
```

## Configuration

All settings are YAML and can be edited by hand:

- `config/config.yaml`: wake word, audio, speech-to-text, LLM, executor, hotkeys, on-screen pill, privacy
- `config/apps.yaml`: apps that open without a question (other installed apps ask once, then join `%LOCALAPPDATA%\Bindu\learned_apps.yaml`)
- `config/sites.yaml`: websites `open_url` may open, and search URLs
- `config/commands.yaml`: fast-path phrases

To keep personal settings across rebuilds, copy a file to `%LOCALAPPDATA%\Bindu\config\`; that copy wins. Logs go to `%LOCALAPPDATA%\Bindu\logs` (JSON Lines, kept 7 days).

## Build and start at login

```powershell
scripts\build.bat
scripts\install_task.bat -Start
```

`build.bat` installs the pinned requirements, runs the tests, builds `dist\Bindu\Bindu.exe` with PyInstaller, copies it to `%LOCALAPPDATA%\Programs\Bindu\` and zips a backup. `install_task.bat` registers a Task Scheduler task that starts Bindu 30 seconds after you log on, without administrator rights; `-Start` also starts it now. A small watchdog (`--supervise`) restarts Bindu if it crashes; **Quit Bindu** in the tray menu stops both until the next login. To remove it: `Unregister-ScheduledTask -TaskName Bindu`.

The LLM loads only when a command needs it and is dropped 10 minutes after the last one (`llm.keep_alive`), so the first such command can take up to a minute. Set `llm.preload: true` and a longer `keep_alive` to trade 3–4 GB of RAM for speed. Fast-path commands never load it. If the microphone disappears (sleep, unplugged headset), Bindu reopens it by itself.

## Privacy

Audio is processed in memory and never written to disk unless `privacy.keep_audio` is `true`. Ollama listens only on `127.0.0.1`. Nothing is sent to the internet.
