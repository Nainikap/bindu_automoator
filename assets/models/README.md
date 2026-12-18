# Models

- **Wake word:** openWakeWord downloads its ready-made `hey_jarvis` model on first use. A custom "bindu" model (version 2) goes here as `bindu.onnx` or `bindu.tflite`.
- **Whisper:** faster-whisper downloads `base.en` to its cache on first use. To bundle it with `Bindu.exe`, put it in `whisper/` (ignored by Git, it is too big).
- **LLM:** not stored here. Ollama manages it (`ollama pull qwen3:4b`).
