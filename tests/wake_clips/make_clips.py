"""Make the synthetic wake-word clips (phase 7.6, F30 baseline).

Each phrase in PHRASES, said by each voice in VOICES with Oculiz's natural
voice (Kokoro, on this computer), saved clean as 16 kHz mono 16-bit WAV in
tests/wake_clips/synth/: wake-<n>-<voice>.wav says "Hey Oculiz", other-…
must not wake it. tests/wake_clips.py mixes room noise in at run time.

    .venv/bin/python tests/wake_clips/make_clips.py

Needs voice_models/ (the natural voice). Synthetic voices aren't real speech:
docs/idle-cost.md says how to add recorded clips (tests/wake_clips/real/).
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))

WAKE = [
    "Hey Oculiz.",
    "Hey Oculiz, what's on my screen?",
    "Okay Oculiz, open my mail.",
]
OTHER = [
    "Oh, cool.",
    "Okay, cool.",
    "Hey, cool.",
    "Oculus makes headsets.",
    "I bought an Oculus headset yesterday.",
    "Hey Cortana.",
    "Hey, can you pass me the salt?",
    "Thanks for watching!",
    "Let's meet at three tomorrow.",
    "Hey, how are you doing?",
]
VOICES = ["af_heart", "am_michael", "bf_emma", "bm_george"]
# The 5 spoken requests for scripts/first_use_latency.py (requests/req-NN.wav).
REQUESTS = [
    "How do I make a new folder here?",
    "What does this button do?",
    "Tidy up my downloads folder.",
    "Walk me through turning on dark mode.",
    "What's the error on my screen?",
]


def to_16k(audio: np.ndarray, rate: int) -> np.ndarray:
    """Resample with an FFT (24 kHz -> 16 kHz drops everything above 8 kHz)."""
    if rate == 16000:
        return audio.astype(np.float32)
    n = int(round(audio.size * 16000 / rate))
    spec = np.fft.rfft(audio)
    keep = n // 2 + 1
    out = np.fft.irfft(spec[:keep], n) * (n / audio.size)
    return out.astype(np.float32)


def main() -> int:
    from backend.voice import fake_input, natural

    if not natural.available():
        print("the natural voice isn't here (voice_models/)")
        return 1
    k = natural._load()
    out = HERE / "synth"
    out.mkdir(exist_ok=True)
    for kind, phrases in (("wake", WAKE), ("other", OTHER)):
        for i, text in enumerate(phrases, 1):
            for v in VOICES:
                samples, rate = k.create(text, voice=v, speed=1.0, lang="en-us" if v.startswith("a") else "en-gb")
                audio = to_16k(np.asarray(samples, np.float32), rate)
                audio = 0.3 * audio / (np.max(np.abs(audio)) + 1e-9)  # a voice at a normal level
                f = out / f"{kind}-{i:02d}-{v}.wav"
                fake_input.write_wav(str(f), audio)
                print(f, f"{audio.size / 16000:.1f} s")
    req = HERE / "requests"
    req.mkdir(exist_ok=True)
    for i, text in enumerate(REQUESTS, 1):
        samples, rate = k.create(text, voice="af_heart", speed=1.0, lang="en-us")
        audio = to_16k(np.asarray(samples, np.float32), rate)
        audio = 0.3 * audio / (np.max(np.abs(audio)) + 1e-9)
        fake_input.write_wav(str(req / f"req-{i:02d}.wav"), audio)
        print(req / f"req-{i:02d}.wav", f"{audio.size / 16000:.1f} s")
    (req / "requests.txt").write_text("".join(f"req-{i:02d}: {t}\n" for i, t in enumerate(REQUESTS, 1)),
                                      encoding="utf-8")
    (out / "phrases.txt").write_text(
        "".join(f"wake-{i:02d}: {t}\n" for i, t in enumerate(WAKE, 1))
        + "".join(f"other-{i:02d}: {t}\n" for i, t in enumerate(OTHER, 1)), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
