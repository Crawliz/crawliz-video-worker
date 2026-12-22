"""Sound effects for showcase videos, timed from the storyboard: a whoosh on every scene change, a soft pop when a
highlight appears, a click when the pointer clicks, a shimmer on the logo and a riser into the ending.
Everything is synthesised here (no licence to track). Quiet by design: the music carries the video."""
import math, wave
import numpy as np
from scipy.signal import lfilter

SR = 44100


def _lowpass(x, cut):
    a = math.exp(-2 * math.pi * cut / SR)
    return lfilter([1 - a], [1, -a], x)


def cues(storyboard, starts):
    """starts: {scene_id: start_seconds} from the showcase engine's setup()."""
    out = [("shimmer", .25)]
    for sc in storyboard["scenes"]:
        st = starts[sc["id"]]
        if sc["kind"] != "intro":
            out.append(("whoosh", st + .2))
        for m in sc.get("marks", []):
            out.append(("pop", st + m["t"] + .05))
            if m.get("click"):
                out.append(("click", st + m["t"] + .7))
    last = starts[storyboard["scenes"][-1]["id"]]
    out += [("riser", last + .4), ("shimmer", last + 2.25)]
    return out


def make_sfx(seconds, cue_list, path, seed=1):
    rng = np.random.default_rng(seed + 99)
    n = int(seconds * SR)
    mono = np.zeros(n)

    def put(sig, at):
        i = int(at * SR)
        if 0 <= i < n:
            m = min(len(sig), n - i)
            mono[i:i + m] += sig[:m]

    for kind, at in cue_list:
        if kind == "whoosh":
            l = int(.65 * SR); tt = np.arange(l) / SR; nz = rng.standard_normal(l)
            put((_lowpass(nz, 2500) - _lowpass(nz, 350)) * np.sin(np.pi * tt / tt[-1]) ** 2 * .22, at - .3)
        elif kind == "click":
            l = int(.06 * SR); tt = np.arange(l) / SR
            put(np.sin(2 * math.pi * 2100 * tt) * np.exp(-tt * 90) * .25 + rng.standard_normal(l) * np.exp(-tt * 200) * .05, at)
        elif kind == "pop":
            l = int(.18 * SR); tt = np.arange(l) / SR; f = 520 + 380 * np.exp(-tt * 25)
            put(np.sin(2 * math.pi * np.cumsum(f) / SR) * np.exp(-tt * 18) * .14, at)
        elif kind == "riser":
            l = int(1.4 * SR); tt = np.arange(l) / SR; nz = rng.standard_normal(l); k = (tt / tt[-1]) ** 2
            put((_lowpass(nz, 3000) - _lowpass(nz, 500)) * k * .12 + np.sin(2 * math.pi * np.cumsum(300 + 500 * k) / SR) * k * .05, at - 1.4)
        elif kind == "shimmer":
            l = int(1.6 * SR); tt = np.arange(l) / SR
            put(sum(np.sin(2 * math.pi * f * tt) * np.exp(-tt * (2.5 + j)) for j, f in enumerate((1318.5, 1975.5, 2637))) * .06, at)
    a = (np.clip(np.stack([mono, mono], 1), -1, 1) * 32767).astype(np.int16)
    with wave.open(path, "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR); w.writeframes(a.tobytes())
    return path
