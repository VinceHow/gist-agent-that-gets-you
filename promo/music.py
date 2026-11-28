"""An original, light music bed for the promo clips, synthesised from scratch (no samples, no licence needed).

100 BPM, so one bar is 2.4s and the intro's scene changes (7.2s, 14.4s) land on bar lines.
    python3 promo/music.py   -> promo/out/intro.wav, promo/out/future.wav
"""
import wave
from pathlib import Path

import numpy as np

SR = 44100
BPM = 100
BEAT = 60 / BPM
BAR = 4 * BEAT
OUT = Path(__file__).parent / "out"

# Fmaj7 | Cadd9 | Dm7 | Bbmaj7: bass note, arpeggio notes (MIDI)
CHORDS = [
    (53, [65, 69, 72, 76]),
    (48, [64, 67, 72, 74]),
    (50, [62, 65, 69, 72]),
    (46, [65, 69, 70, 74]),
]
ARP = [0, 1, 2, 3, 2, 1, 0, 2]  # eighth notes across one bar


def hz(m):
    return 440 * 2 ** ((m - 69) / 12)


def add(buf, start, sig, pan=0.0, gain=1.0):
    i = int(start * SR)
    if i >= buf.shape[0]:
        return
    sig = sig[: buf.shape[0] - i] * gain
    buf[i : i + len(sig), 0] += sig * (1 - pan) / 2 * 2 ** 0.5
    buf[i : i + len(sig), 1] += sig * (1 + pan) / 2 * 2 ** 0.5


def marimba(m, dur=1.2):
    t = np.arange(int(dur * SR)) / SR
    f = hz(m)
    body = np.sin(2 * np.pi * f * t) * np.exp(-t * 5.5)
    over = 0.22 * np.sin(2 * np.pi * 4 * f * t) * np.exp(-t * 22)
    click = 0.08 * np.sin(2 * np.pi * 10 * f * t) * np.exp(-t * 90)
    attack = np.minimum(1, t / 0.003)
    return (body + over + click) * attack


def pad(notes, dur):
    t = np.arange(int(dur * SR)) / SR
    s = np.zeros_like(t)
    for m in notes:
        f = hz(m - 12)
        for d in (0.997, 1.0, 1.003):
            s += np.sin(2 * np.pi * f * d * t) + 0.18 * np.sin(2 * np.pi * 2 * f * d * t)
    env = np.minimum(1, t / 0.7) * np.minimum(1, (dur - t) / 0.7).clip(0)
    return s * env / (len(notes) * 3)


def bass(m, dur=1.1):
    t = np.arange(int(dur * SR)) / SR
    f = hz(m - 12)
    s = np.sin(2 * np.pi * f * t) + 0.35 * np.sin(2 * np.pi * 2 * f * t) + 0.12 * np.sin(2 * np.pi * 3 * f * t)
    return s * np.minimum(1, t / 0.01) * np.exp(-t * 2.2)


RNG = np.random.default_rng(7)


def shaker():
    t = np.arange(int(0.12 * SR)) / SR
    n = RNG.standard_normal(len(t))
    n = np.diff(n, prepend=0)  # crude high-pass
    return n * np.exp(-t * 45) * np.minimum(1, t / 0.004)


def kick():
    t = np.arange(int(0.35 * SR)) / SR
    f = 50 + 70 * np.exp(-t * 30)
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 11)


def reverb(x, secs=1.9, mix=0.22):
    n = int(secs * SR)
    t = np.arange(n) / SR
    ir = np.stack([RNG.standard_normal(n), RNG.standard_normal(n)], 1) * np.exp(-t * 3.2)[:, None]
    ir[: int(0.012 * SR)] = 0
    size = 1 << int(np.ceil(np.log2(len(x) + n)))
    wet = np.stack([np.fft.irfft(np.fft.rfft(x[:, c], size) * np.fft.rfft(ir[:, c], size), size)[: len(x)] for c in (0, 1)], 1)
    wet *= np.abs(x).max() / (np.abs(wet).max() + 1e-9)
    return x * (1 - mix) + wet * mix


def track(total, plan, ending):
    """plan: per bar, the set of parts playing. ending: (bar where the final chord lands, chord index)."""
    buf = np.zeros((int((total + 2) * SR), 2))
    end_bar, end_chord = ending
    for b, parts in enumerate(plan):
        if b >= end_bar:
            break
        root, notes = CHORDS[b % 4]
        t0 = b * BAR
        add(buf, t0, pad(notes, BAR + 0.4), gain=0.32)
        if "arp" in parts:
            for k, idx in enumerate(ARP):
                if "half" in parts and k >= 4:
                    break
                add(buf, t0 + k * BEAT / 2, marimba(notes[idx] + (12 if "high" in parts and k % 2 else 0)),
                    pan=-0.35 if k % 2 else 0.35, gain=0.30 if k % 2 else 0.36)
        if "bass" in parts:
            add(buf, t0, bass(root), gain=0.42)
            add(buf, t0 + 2.5 * BEAT, bass(root, 0.6), gain=0.28)
        if "shaker" in parts:
            for k in range(8):
                add(buf, t0 + k * BEAT / 2, shaker(), pan=0.5, gain=0.05 if k % 2 == 0 else 0.09)
        if "kick" in parts:
            add(buf, t0, kick(), gain=0.32)
            add(buf, t0 + 2 * BEAT, kick(), gain=0.24)
    # the final chord: a rolled marimba chord over a long pad
    root, notes = CHORDS[end_chord]
    t0 = end_bar * BAR
    hold = total - t0 + 1
    add(buf, t0, pad(notes, hold), gain=0.36)
    add(buf, t0, bass(root, 2.5), gain=0.4)
    for k, m in enumerate(notes + [notes[0] + 12]):
        add(buf, t0 + k * 0.06, marimba(m, 3.0), pan=-0.3 + 0.15 * k, gain=0.3)

    buf = reverb(buf)[: int(total * SR)]
    t = np.arange(len(buf)) / SR
    fade = np.minimum(1, t / 0.4) * np.clip((total - t) / 1.8, 0, 1)
    buf *= fade[:, None]
    return buf / np.abs(buf).max() * 10 ** (-3 / 20)  # peak at -3 dBFS


def write(path, x):
    pcm = (x * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())
    print(path)


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    A, B, C, D = {"arp"}, {"arp", "bass", "shaker"}, {"arp", "bass", "shaker", "kick"}, {"arp", "high", "bass", "shaker", "kick"}
    # intro: brand (bars 0-2) light; the problem (3-5) adds groove; legwork (6-7) adds a pulse; the line (8) thins out
    write(OUT / "intro.wav", track(24.5, [A, A, A, B, B, B, C, C, {"arp", "half"}], ending=(9, 0)))
    # future: a brighter lift into the money scene, then home on the end card
    write(OUT / "future.wav", track(23.0, [A, A, B, B, C, D, D, {"arp", "bass"}], ending=(8, 0)))
