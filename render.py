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


def render_reel(spec, out_mp4, out_cover, seed=0, log=print):
    from playwright.sync_api import sync_playwright
    tmp = os.path.dirname(os.path.abspath(out_mp4))
    bpm = spec.get("bpm") or 112
    spec = {**spec, "bpm": bpm, "seed": seed % 5}
    silent = os.path.join(tmp, "video.mp4")
    t0 = time.time()
    with sync_playwright() as p:
        exe = _chrome()
        b = p.chromium.launch(**({"executable_path": exe} if exe else {}), args=["--font-render-hinting=none", "--disable-lcd-text"])
        page = b.new_page(viewport={"width": W, "height": H}, device_scale_factor=1)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto((HERE / "motion" / "reel.html").as_uri())
        meta = page.evaluate("(s) => window.setup(s)", spec)
        if errors:
            raise RuntimeError("reel engine error: " + errors[0][:300])
        dur = float(meta["duration"])
        frames = int(round(dur * FPS))
        log(f"rendering {frames} frames ({dur:.1f}s, scenes {meta['scenes']})")
        enc = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", str(FPS), "-c:v", "mjpeg", "-i", "-",
                                "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-pix_fmt", "yuv420p", "-r", str(FPS), silent], stdin=subprocess.PIPE)
        for f in range(frames):
            page.evaluate("(t) => window.seek(t)", f / FPS)
            enc.stdin.write(page.screenshot(type="jpeg", quality=93))
        enc.stdin.close()
        if enc.wait() != 0:
            raise RuntimeError("ffmpeg couldn't encode the frames")
        # cover: the moment the first headline has fully landed
        page.evaluate("(t) => window.seek(t)", min(dur - 0.1, 2.2))
        page.screenshot(path=out_cover, type="jpeg", quality=90)
        b.close()
    log(f"frames done in {time.time() - t0:.0f}s")
    # music made for this reel, at the same tempo as the cuts
    wav = os.path.join(tmp, "music.wav")
    mus = make_music(dur, wav, bpm=bpm, seed=seed)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", silent, "-i", wav, "-map", "0:v", "-map", "1:a", "-t", f"{dur:.3f}",
                    "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-profile:v", "high", "-level", "4.1", "-pix_fmt", "yuv420p",
                    "-af", "loudnorm=I=-14:TP=-1.5:LRA=11", "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-movflags", "+faststart", out_mp4], check=True)
    return {"duration": dur, "scenes": meta["scenes"], "music": f"Crawliz original ({mus['key']} major, {bpm} BPM)", "engine": "motion-v2"}


if __name__ == "__main__":
    import sys
    spec = json.load(open(sys.argv[1]))
    out = sys.argv[2] if len(sys.argv) > 2 else "reel.mp4"
    print(render_reel(spec, out, out.rsplit(".", 1)[0] + "-cover.jpg", seed=int(sys.argv[3]) if len(sys.argv) > 3 else 1))
