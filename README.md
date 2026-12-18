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
- **Safety:** the LLM only proposes. Every step must be an allowed ability with valid arguments; apps and sites come from allow-lists; shutdown, restart, sleep and closing windows wait for Enter. "Jarvis stop" or **Ctrl+Alt+J** cancels at any time.

## Status

| Phase | What | State |
| --- | --- | --- |
| 0 | Machine setup (Python, Ollama, mic) | in progress |
| 1 | Abilities and executor (typed plans) | not started |
| 2 | Fast path (typed text) | not started |
| 3 | LLM planner (typed text) | not started |
| 4 | Speech-to-text, push-to-talk | not started |
| 5 | Wake word | not started |
| 6 | Safety and tray UI | not started |
| 7 | Packaged background app | not started |

## Requirements

- Windows 10 or 11, 64-bit, run as a normal user (never as administrator)
- Python 3.11, 64-bit
- [Ollama](https://ollama.com) with a small tool-calling model, e.g. `ollama pull qwen3:4b`
- About 4–5 GB of free RAM while running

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
ollama run qwen3:4b "say hi"
```

Windows settings (microphone access for desktop apps, power mode, notifications) are listed in the build plan under *Windows permissions and setup*.

## Project layout

```
bindu/            the Python package, one module per pipeline part
  audio/          microphone, wake word, VAD recorder
  stt/            faster-whisper wrapper
  brain/          router, Ollama client, prompts, plan validation
  abilities/      everything Bindu is allowed to do (registry + abilities)
  ui/             tray icon and confirmation toasts
  executor.py     runs plans, confirmations, stop
config/           config.yaml, apps.yaml, sites.yaml, commands.yaml
assets/           icons, beep sounds, wake-word models
tests/            pytest suite and the golden sentence → plan set
scripts/          build.bat (PyInstaller) and install_task.bat (start at login)
docs/             architecture and build plan
```

## Configuration

All settings are YAML and can be edited by hand:

- `config/config.yaml`: wake word, audio, speech-to-text, LLM, executor, hotkeys, privacy
- `config/apps.yaml`: apps `open_app` may launch
- `config/sites.yaml`: websites `open_url` may open, and search URLs
- `config/commands.yaml`: fast-path phrases

To keep personal settings across rebuilds, copy a file to `%LOCALAPPDATA%\Bindu\config\`; that copy wins. Logs go to `%LOCALAPPDATA%\Bindu\logs` (JSON Lines, kept 7 days).

## Build and start at login

```powershell
scripts\build.bat
scripts\install_task.bat
```

`build.bat` installs the pinned requirements, runs the tests, builds `dist\Bindu\Bindu.exe` with PyInstaller, copies it to `%LOCALAPPDATA%\Programs\Bindu\` and zips a backup. `install_task.bat` registers a Task Scheduler task that starts Bindu 30 seconds after you log on, without administrator rights.

## Privacy

Audio is processed in memory and never written to disk unless `privacy.keep_audio` is `true`. Ollama listens only on `127.0.0.1`. Nothing is sent to the internet.
