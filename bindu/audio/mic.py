"""Microphone stream and ring buffer.

Reads 80 ms frames (16 kHz, mono) with `sounddevice` into a ring buffer that
holds the last 2 seconds. Nothing is written to disk unless
`privacy.keep_audio` is true.

Phase 4.
"""

from __future__ import annotations
