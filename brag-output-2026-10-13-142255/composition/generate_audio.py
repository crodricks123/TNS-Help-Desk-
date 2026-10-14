"""Create the short, original TNS Help Desk ambient bed with the Python stdlib."""

import math
import struct
import wave
from pathlib import Path


RATE = 22_050
DURATION = 24
OUT = Path(__file__).parent / "assets" / "ambient-bed.wav"

# Calm, consonant voicings: Fmaj7, Cadd9, Am7, G6. No third-party audio.
CHORDS = [
    (174.61, 220.00, 261.63, 329.63),
    (130.81, 196.00, 261.63, 293.66),
    (110.00, 164.81, 220.00, 261.63),
    (146.83, 196.00, 246.94, 293.66),
]
PLUCKS = (523.25, 587.33, 659.25, 587.33, 493.88, 440.00, 523.25, 587.33)


def smoothstep(value: float) -> float:
    value = min(1.0, max(0.0, value))
    return value * value * (3.0 - 2.0 * value)


def main() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    total = RATE * DURATION
    with wave.open(str(OUT), "wb") as audio:
        audio.setnchannels(2)
        audio.setsampwidth(2)
        audio.setframerate(RATE)
        chunk = bytearray()
        for frame in range(total):
            time = frame / RATE
            chord_index = min(3, int(time / 6))
            local_time = time - chord_index * 6
            chord = CHORDS[chord_index]
            pad = sum(
                math.sin(2 * math.pi * frequency * time + phase) * level
                for frequency, phase, level in zip(chord, (0.1, 0.8, 1.4, 2.1), (0.17, 0.14, 0.12, 0.08))
            )
            # Glide between chord colors in the final 0.7 sec of each section.
            if chord_index < len(CHORDS) - 1 and local_time > 5.3:
                next_chord = CHORDS[chord_index + 1]
                blend = smoothstep((local_time - 5.3) / 0.7)
                next_pad = sum(
                    math.sin(2 * math.pi * frequency * time + phase) * level
                    for frequency, phase, level in zip(next_chord, (0.1, 0.8, 1.4, 2.1), (0.17, 0.14, 0.12, 0.08))
                )
                pad = pad * (1 - blend) + next_pad * blend

            pluck_index = int(time / 2.4) % len(PLUCKS)
            pluck_age = time % 2.4 - 0.35
            pluck = 0.0
            if 0 <= pluck_age < 1.2:
                pluck = math.sin(2 * math.pi * PLUCKS[pluck_index] * pluck_age) * math.exp(-4.2 * pluck_age) * 0.12

            fade_in = smoothstep(time / 1.1)
            fade_out = smoothstep((DURATION - time) / 1.5)
            value = (pad + pluck) * fade_in * fade_out * 0.58
            sample = max(-1.0, min(1.0, value))
            packed = struct.pack("<hh", int(sample * 32767), int(sample * 32767))
            chunk.extend(packed)
            if len(chunk) >= 64 * 1024:
                audio.writeframesraw(chunk)
                chunk.clear()
        if chunk:
            audio.writeframesraw(chunk)
        audio.writeframes(b"")
    print(f"Created {OUT} ({OUT.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
