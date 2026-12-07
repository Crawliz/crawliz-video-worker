"""Crawliz reel music: an upbeat, original instrumental made from scratch for every reel.

Nothing is downloaded, so a reel can never go out silent, and there is no licence to track
(the music is generated here, so it is ours). The tempo matches the reel engine (112 BPM by
default), so slide changes land on the beat. A per-reel seed picks the key, chord progression,
groove and sound, so reels don't all sound the same.
"""
import math, random, wave
import numpy as np  # needs numpy and scipy (pip install numpy scipy)

SR = 44100

PROGRESSIONS = [  # scale degrees (0 = I) of four chords, one per bar
    [0, 4, 5, 3],   # I V vi IV
    [5, 3, 0, 4],   # vi IV I V
    [0, 5, 3, 4],   # I vi IV V
    [3, 0, 4, 5],   # IV I V vi
]
MAJOR = [0, 2, 4, 5, 7, 9, 11]


def _env(n, a, r):
    e = np.ones(n)
    a, r = int(a * SR), int(r * SR)
    if a: e[:a] = np.linspace(0, 1, a)
    if r: e[-r:] *= np.linspace(1, 0, r)
    return e


def _lowpass_fast(x, cutoff):
    """One-pole low-pass filter (smooth, warm)."""
    from scipy.signal import lfilter
    a = math.exp(-2 * math.pi * cutoff / SR)
    return lfilter([1 - a], [1, -a], x)


def _saw(f, t):
    return 2 * ((f * t) % 1.0) - 1


def make_music(seconds, path, bpm=112, seed=0):
    rnd = random.Random(seed)
    beat = 60.0 / bpm
    n = int(seconds * SR) + SR
    t = np.arange(n) / SR
    mix = np.zeros((n, 2))
    key = rnd.choice([0, 2, 5, 7, 9])          # C, D, F, G, A
    prog = rnd.choice(PROGRESSIONS)
    base = 48 + key                               # MIDI note of the bass root (C3 area)
    bright = rnd.uniform(1800, 3200)
    hz = lambda m: 440.0 * 2 ** ((m - 69) / 12)

    def chord(deg):
        notes = [MAJOR[(deg + k) % 7] + 12 * ((deg + k) // 7) for k in (0, 2, 4, 6)]
        return [base + 12 + x for x in notes]

    bar = beat * 4
    bars = int(math.ceil(seconds / bar)) + 1
    # --- kick + sidechain envelope ---
    kick = np.zeros(n); duck = np.ones(n)
    kl = int(0.32 * SR); kt = np.arange(kl) / SR
    kick_wave = np.sin(2 * math.pi * (45 * kt + (110 / 18) * (1 - np.exp(-18 * kt)))) * np.exp(-kt * 9)
    for b in range(int(seconds / beat) + 2):
        i = int(b * beat * SR)
        if i >= n: break
        m = min(kl, n - i); kick[i:i + m] += kick_wave[:m]
        d = int(0.22 * SR); m2 = min(d, n - i); duck[i:i + m2] = np.minimum(duck[i:i + m2], 0.35 + 0.65 * (np.arange(m2) / d) ** 1.5)
    # --- clap on 2 and 4, hats on the off-beats ---
    rng = np.random.default_rng(seed)
    perc = np.zeros(n)
    cl = int(0.18 * SR); clap = rng.standard_normal(cl) * np.exp(-np.arange(cl) / SR * 22)
    clap = clap - _lowpass_fast(clap, 900)
    hl = int(0.05 * SR); hat = rng.standard_normal(hl) * np.exp(-np.arange(hl) / SR * 70)
    hat = hat - _lowpass_fast(hat, 6000)
    swing = rnd.uniform(0, 0.04)
    for b in range(int(seconds / beat) + 2):
        i = int(b * beat * SR)
        if b % 2 == 1 and i < n:
            m = min(cl, n - i); perc[i:i + m] += clap[:m] * 0.55
        j = int((b + 0.5 + swing) * beat * SR)
        if j < n:
            m = min(hl, n - j); perc[j:j + m] += hat[:m] * 0.35
        k = int((b + 0.25) * beat * SR)
        if k < n and rnd.random() < 0.5:
            m = min(hl, n - k); perc[k:k + m] += hat[:m] * 0.15
    # --- pads, bass, pluck arpeggio ---
    pad = np.zeros(n); bass = np.zeros(n); pluck = np.zeros(n)
    for bi in range(bars):
        deg = prog[bi % 4]; notes = chord(deg)
        s0 = int(bi * bar * SR); s1 = min(n, int((bi + 1) * bar * SR))
        if s0 >= n: break
        tt = t[s0:s1] - t[s0]; L = s1 - s0
        e = _env(L, 0.08, 0.25)
        for m in notes:
            f = hz(m)
            pad[s0:s1] += (_saw(f * 0.997, tt) + _saw(f * 1.004, tt)) * e * 0.06
        # bass: eighth notes on the root, octave jump on the last one
        root = base + MAJOR[deg % 7] + (12 if deg >= 7 else 0)
        for q in range(8):
            a = s0 + int(q * beat / 2 * SR); L2 = int(beat / 2 * SR * 0.9)
            if a >= n: break
            L2 = min(L2, n - a); tq = np.arange(L2) / SR
            mnote = root - 12 + (12 if q == 7 else 0)
            v = np.sin(2 * math.pi * hz(mnote) * tq) + 0.3 * np.sin(4 * math.pi * hz(mnote) * tq)
            bass[a:a + L2] += np.tanh(1.6 * v) * np.exp(-tq * 3) * _env(L2, 0.004, 0.02) * 0.32
        # pluck: sixteenth-note arpeggio up the chord, an octave higher
        pattern = rnd.choice([[0, 1, 2, 3, 2, 1, 0, 1], [0, 2, 1, 3, 0, 2, 3, 1], [3, 2, 1, 0, 1, 2, 3, 2]])
        for q in range(16):
            a = s0 + int(q * beat / 4 * SR)
            if a >= n: break
            L3 = min(int(0.2 * SR), n - a); tq = np.arange(L3) / SR
            f = hz(notes[pattern[q % 8]] + 12)
            tri = 2 * np.abs(2 * ((f * tq) % 1) - 1) - 1
            pluck[a:a + L3] += tri * np.exp(-tq * 16) * _env(L3, 0.002, 0.01) * 0.09
    pad = _lowpass_fast(pad, bright) * duck
    pluck = _lowpass_fast(pluck, 5200) * (0.6 + 0.4 * duck)
    bass = bass * (0.55 + 0.45 * duck)
    # intro: drums come in after the first bar; a short riser into the first cut
    intro = int(bar * SR)
    perc[:intro] *= np.linspace(0, 1, intro) ** 2
    kick[:intro // 2] *= 0.0
    # stereo: pads and plucks slightly wide
    L = kick * 0.9 + bass + perc * 0.9 + pad * 1.0 + pluck * 0.8
    R = kick * 0.9 + bass + perc * 1.0 + np.roll(pad, 220) * 1.0 + np.roll(pluck, 330) * 0.8
    out = np.stack([L, R], axis=1)[: int(seconds * SR)]
    # fades and loudness
    fi, fo = int(0.15 * SR), int(1.2 * SR)
    out[:fi] *= np.linspace(0, 1, fi)[:, None]; out[-fo:] *= np.linspace(1, 0, fo)[:, None]
    out = np.tanh(out * 0.9)
    out *= 0.5 / max(1e-6, np.sqrt(np.mean(out ** 2)) * 4)   # about -16 dBFS RMS, room under the peak
    out = np.clip(out, -0.95, 0.95)
    pcm = (out * 32767).astype(np.int16)
    with wave.open(path, "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR); w.writeframes(pcm.tobytes())
    return {"bpm": bpm, "key": ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"][key], "progression": prog}


if __name__ == "__main__":
    import sys
    print(make_music(float(sys.argv[1]) if len(sys.argv) > 1 else 20, sys.argv[2] if len(sys.argv) > 2 else "music.wav", seed=int(sys.argv[3]) if len(sys.argv) > 3 else 1))
