"""Render a motion-designed reel: browser frames (motion/reel.html) + generated music -> MP4.

render_reel(spec, out_mp4, out_cover, seed) -> checks dict
spec = {"brand": {...}, "slides": [...]} (see motion/reel.html and worker.py)
Needs: playwright (Python) + a Chrome/Chromium, ffmpeg, numpy, scipy.
"""
import json, os, pathlib, shutil, subprocess, time
from music import make_music

HERE = pathlib.Path(__file__).resolve().parent
W, H, FPS = 1080, 1920, 30


def _chrome():
    for p in (os.environ.get("CHROME_PATH"), "/usr/bin/google-chrome", "/usr/bin/google-chrome-stable", "/usr/bin/chromium", "/usr/bin/chromium-browser"):
        if p and os.path.exists(p):
            return p
    return None  # let Playwright use its own browser


def _open(p, spec, vw, vh):
    exe = _chrome()
    b = p.chromium.launch(**({"executable_path": exe} if exe else {}), args=["--font-render-hinting=none", "--disable-lcd-text"])
    page = b.new_page(viewport={"width": vw, "height": vh}, device_scale_factor=1)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto((HERE / "motion" / "reel.html").as_uri())
    meta = page.evaluate("(s) => window.setup(s)", spec)
    if errors:
        raise RuntimeError("reel engine error: " + errors[0][:300])
    return b, page, meta


def _render_part(spec, vw, vh, f0, f1, out):
    """Renders frames f0..f1-1 into one video part (runs in its own process)."""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b, page, _ = _open(p, spec, vw, vh)
        enc = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", str(FPS), "-c:v", "mjpeg", "-i", "-",
                                "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-pix_fmt", "yuv420p", "-r", str(FPS), out], stdin=subprocess.PIPE)
        for f in range(f0, f1):
            page.evaluate("(t) => window.seek(t)", f / FPS)
            enc.stdin.write(page.screenshot(type="jpeg", quality=93))
        enc.stdin.close()
        if enc.wait() != 0:
            raise RuntimeError("ffmpeg couldn't encode the frames")
        b.close()


def render_reel(spec, out_mp4, out_cover, seed=0, log=print, voice_files=None):
    """voice_files: optional list (one per slide, None for silent slides) of local WAV paths. Scenes then last
    as long as their line, captions follow the voice, and the music sits quietly underneath."""
    from playwright.sync_api import sync_playwright
    tmp = os.path.dirname(os.path.abspath(out_mp4))
    bpm = spec.get("bpm") or 112
    spec = {**spec, "bpm": bpm, "seed": seed % 5}
    silent = os.path.join(tmp, "video.mp4")
    t0 = time.time()
    vw, vh = (1920, 1080) if spec.get("aspect") == "16:9" else (W, H)
    # 1) lay the reel out once to learn its length and scene timings (and grab the cover)
    with sync_playwright() as p:
        b, page, meta = _open(p, spec, vw, vh)
        dur = float(meta["duration"])
        page.evaluate("(t) => window.seek(t)", min(dur - 0.1, 2.2))   # cover: the first headline has landed
        page.screenshot(path=out_cover, type="jpeg", quality=90)
        b.close()
    frames = int(round(dur * FPS))
    # 2) render the frames in parallel parts (one browser per CPU core), then join the parts
    n = max(1, min(int(os.environ.get("RENDER_PARTS") or (os.cpu_count() or 2)), 4, frames // 90 or 1))
    log(f"rendering {frames} frames in {n} part(s) ({dur:.1f}s, scenes {meta['scenes']})")
    bounds = [(k * frames // n, (k + 1) * frames // n) for k in range(n)]
    parts = [os.path.join(tmp, f"part{k}.mp4") for k in range(n)]
    if n == 1:
        _render_part(spec, vw, vh, bounds[0][0], bounds[0][1], parts[0])
    else:
        import multiprocessing as mp
        ctx = mp.get_context("spawn")
        with ctx.Pool(n) as pool:
            pool.starmap(_render_part, [(spec, vw, vh, a, z, parts[k]) for k, (a, z) in enumerate(bounds)])
    lst = os.path.join(tmp, "parts.txt")
    open(lst, "w").write("".join(f"file '{os.path.basename(x)}'\n" for x in parts))
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", silent], check=True, cwd=tmp)
    log(f"frames done in {time.time() - t0:.0f}s")
    # music made for this reel, at the same tempo as the cuts
    wav = os.path.join(tmp, "music.wav")
    mus = make_music(dur, wav, bpm=bpm, seed=seed)
    voiced = [(i, f) for i, f in enumerate(voice_files or []) if f]
    # storage takes files up to 50 MB: long videos get a bitrate ceiling so they land around 44 MB (short ones are untouched)
    kbps = int((44 * 8 * 1024) / max(dur, 1) - 170)
    cap = ["-maxrate", f"{kbps}k", "-bufsize", f"{kbps * 2}k"] if kbps < 6000 else []
    if voiced:
        # each line starts with its scene (plus a short lead-in); music ducked well under the voice
        lead = float(meta.get("voiceLead", 0.35)); starts = meta["starts"]
        ins = ["-i", silent, "-i", wav]; parts = []
        for k, (i, f) in enumerate(voiced):
            ins += ["-i", f]; ms = int((starts[i] + lead) * 1000)
            parts.append(f"[{k + 2}:a]aresample=44100,aformat=channel_layouts=stereo,adelay={ms}|{ms}[v{k}]")
        vmix = "".join(f"[v{k}]" for k in range(len(voiced)))
        graph = ";".join(parts) + f";{vmix}amix=inputs={len(voiced)}:normalize=0,volume=1.0[vo];" \
                f"[1:a]volume=0.16[mu];[vo][mu]amix=inputs=2:normalize=0:duration=longest,loudnorm=I=-14:TP=-1.5:LRA=11[a]"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *ins, "-filter_complex", graph, "-map", "0:v", "-map", "[a]", "-t", f"{dur:.3f}",
                        "-c:v", "libx264", "-preset", "medium", "-crf", "19", *cap, "-profile:v", "high", "-level", "4.1", "-pix_fmt", "yuv420p",
                        "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-movflags", "+faststart", out_mp4], check=True)
    else:
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", silent, "-i", wav, "-map", "0:v", "-map", "1:a", "-t", f"{dur:.3f}",
                        "-c:v", "libx264", "-preset", "medium", "-crf", "19", *cap, "-profile:v", "high", "-level", "4.1", "-pix_fmt", "yuv420p",
                        "-af", "loudnorm=I=-14:TP=-1.5:LRA=11", "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-movflags", "+faststart", out_mp4], check=True)
    return {"duration": dur, "scenes": meta["scenes"], "music": f"Crawliz original ({mus['key']} major, {bpm} BPM)", "engine": "motion-v2",
            "voice": bool(voiced), "aspect": spec.get("aspect") or "9:16"}


if __name__ == "__main__":
    import sys
    spec = json.load(open(sys.argv[1]))
    out = sys.argv[2] if len(sys.argv) > 2 else "reel.mp4"
    print(render_reel(spec, out, out.rsplit(".", 1)[0] + "-cover.jpg", seed=int(sys.argv[3]) if len(sys.argv) > 3 else 1))
