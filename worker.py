#!/usr/bin/env python3
"""Crawliz video worker.

Runs on GitHub Actions. Asks the Crawliz server for queued video jobs, makes the video with ffmpeg,
uploads it to the one-time upload links the server hands out, and reports back.

Jobs:
  yt_video   a YouTube Short (9:16) or longer video (16:9) with a voiceover and captions, made from a script
  post_reel  an approved carousel/single post -> a 9:16 motion-designed reel (render.py + motion/reel.html):
             headlines type out or land word by word, list items tick in, screenshots rise in a phone or
             browser and zoom to what matters, beat-timed transitions, original music made for each reel.
  showcase   a product's real screenshots -> a motion-designed product video (motion/showcase.html): camera moves to
             the parts that matter, highlights, pointer clicks, captions, intro and outro; storyboard written by the server.
  frames     an uploaded screen recording -> 6 preview frames + a contact sheet.

Music: a royalty-free track (CC0, FreePD.com) picked per video, never one the brand heard in its last few videos;
if none can be downloaded, music is generated so a video never goes out silent.

The worker holds no secrets: it proves who it is with GitHub's own signed identity token,
which the server checks belongs to this repository.
Local test (no server):  python3 worker.py --local slide1.png slide2.png ... --out reel.mp4
"""
import json, os, random, shutil, subprocess, sys, tempfile, time, urllib.parse, urllib.request

API = os.environ.get("CRAWLIZ_VIDEO_API", "https://kbygadnyvxptfcskvrpr.supabase.co/functions/v1/video")
W, H, FPS = 1080, 1920, 30
SLIDE_SECONDS = 4.0      # each slide on screen
SINGLE_SECONDS = 8.0     # a one-slide post becomes a short 8 s reel
XFADE = 0.45             # transition length
BUDGET_SECONDS = int(os.environ.get("BUDGET_SECONDS", "480"))  # stop taking new jobs after ~8 minutes

# Music comes from Crawliz's own music library (table music_tracks, files in Crawliz storage): the server picks a track
# per video and sends {"url", "name", "source"}. (The old FreePD links stopped working on 22 Dec 2026: 404/403.)
TRANSITIONS = ["fade", "smoothleft", "slideleft", "circleopen", "smoothup", "fadeblack", "wipeleft"]


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def run(cmd):
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(f"{os.path.basename(cmd[0])} failed: {p.stderr[-1500:]}")
    return p.stdout


def fetch(url, dest, timeout=60):
    req = urllib.request.Request(url, headers={"User-Agent": "CrawlizVideoWorker/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r, open(dest, "wb") as f:
        shutil.copyfileobj(r, f)
    return dest


# ---------- talking to the Crawliz server ----------
def id_token():
    """GitHub Actions OIDC token for audience crawliz-video (needs `permissions: id-token: write`)."""
    url, tok = os.environ.get("ACTIONS_ID_TOKEN_REQUEST_URL"), os.environ.get("ACTIONS_ID_TOKEN_REQUEST_TOKEN")
    if not url or not tok:
        raise RuntimeError("No GitHub identity token available (run this inside GitHub Actions)")
    req = urllib.request.Request(url + "&audience=crawliz-video", headers={"Authorization": f"Bearer {tok}"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)["value"]


def api(body):
    data = json.dumps(body).encode()
    req = urllib.request.Request(API, data=data, method="POST", headers={"Content-Type": "application/json", "Authorization": f"Bearer {id_token()}"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"server said {e.code}: {e.read()[:300]!r}")


def upload(slot, path, ctype):
    """PUT a file to a Supabase one-time signed upload URL."""
    url = slot.get("signedUrl") or slot.get("signedURL")
    if not url:
        raise RuntimeError("no upload link from the server")
    if url.startswith("/"):
        url = API.split("/functions/")[0] + "/storage/v1" + url
    with open(path, "rb") as f:
        data = f.read()
    req = urllib.request.Request(url, data=data, method="PUT", headers={"Content-Type": ctype, "x-upsert": "true", "cache-control": "max-age=31536000"})
    with urllib.request.urlopen(req, timeout=300) as r:
        if r.status >= 300:
            raise RuntimeError(f"upload failed ({r.status})")


# ---------- making the reel ----------
def pick_music(workdir, track):
    """Downloads the library track the server picked. None = no library track: render.py generates music instead."""
    if not track or not track.get("url"):
        return None, None
    dest = os.path.join(workdir, "music" + (os.path.splitext(urllib.parse.urlparse(track["url"]).path)[1] or ".mp3"))
    try:
        fetch(track["url"], dest, timeout=60)
        if os.path.getsize(dest) > 100_000:
            log("music:", track.get("name"))
            return dest, track.get("name")
    except Exception as e:
        log("music unavailable:", track.get("name"), str(e)[:80])
    return None, None


def probe(path):
    out = json.loads(run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", path]))
    v = next((s for s in out["streams"] if s["codec_type"] == "video"), {})
    a = next((s for s in out["streams"] if s["codec_type"] == "audio"), None)
    return {"duration": float(out["format"].get("duration", 0)), "width": v.get("width"), "height": v.get("height"),
            "has_audio": a is not None, "codec": v.get("codec_name"), "bytes": int(out["format"].get("size", 0))}


def make_reel(images, out_mp4, out_cover, seed="x", music=True):
    """images: local paths of the post's slides (any size; usually 1080x1350). Returns checks dict."""
    n = len(images)
    if not n:
        raise RuntimeError("the post has no slide images")
    rnd = random.Random(seed)
    per = SINGLE_SECONDS if n == 1 else SLIDE_SECONDS
    # each clip is a bit longer than its slot so the transitions overlap
    clip = per + (XFADE if n > 1 else 0)
    frames = int(round(clip * FPS))
    tmp = os.path.dirname(out_mp4) or "."
    clips = []
    for i, img in enumerate(images):
        # motion: alternate zoom in / zoom out / slow pans so it never feels repetitive
        kind = ["in", "out", "panup", "in", "pandown", "out"][(i + rnd.randint(0, 5)) % 6]
        zmax = 1.04  # gentle: crops at most 2% per edge, so logos and corner text stay in frame
        if kind == "in":
            z, x, y = f"1+({zmax}-1)*on/{frames}", "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"
        elif kind == "out":
            z, x, y = f"{zmax}-({zmax}-1)*on/{frames}", "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"
        elif kind == "panup":
            z, x, y = f"{zmax}", "iw/2-(iw/zoom/2)", f"(ih-ih/zoom)*(1-on/{frames})"
        else:
            z, x, y = f"{zmax}", "iw/2-(iw/zoom/2)", f"(ih-ih/zoom)*on/{frames}"
        c = os.path.join(tmp, f"clip{i}.mp4")
        fg_h = int(round(W * 1350 / 1080))  # slide area, keeps the 4:5 post shape
        filt = (
            # background: the same slide, filling 9:16, blurred and dimmed so the slide pops
            f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=28:2,eq=brightness=-0.12:saturation=1.1,setsar=1[bg];"
            # foreground: the slide itself with gentle motion (render at 2x first so the zoom is smooth)
            f"[0:v]scale={W*2}:{fg_h*2}:force_original_aspect_ratio=decrease,pad={W*2}:{fg_h*2}:(ow-iw)/2:(oh-ih)/2:color=black@0,"
            f"zoompan=z='{z}':x='{x}':y='{y}':d=1:s={W}x{fg_h}:fps={FPS},setsar=1[fg];"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2:shortest=1,format=yuv420p[v]"
        )
        run(["ffmpeg", "-y", "-loglevel", "error", "-loop", "1", "-framerate", str(FPS), "-t", f"{clip:.3f}", "-i", img,
             "-filter_complex", filt, "-map", "[v]", "-frames:v", str(frames), "-r", str(FPS),
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", c])
        clips.append(c)
    # join with transitions
    total = per * n
    if n == 1:
        video = clips[0]
    else:
        inputs, chain, prev, off = [], "", "0:v", 0.0
        for c in clips:
            inputs += ["-i", c]
        for i in range(1, n):
            off = per * i
            t = TRANSITIONS[(i + rnd.randint(0, 6)) % len(TRANSITIONS)]
            label = f"x{i}"
            chain += f"[{prev}][{i}:v]xfade=transition={t}:duration={XFADE}:offset={off:.3f}[{label}];"
            prev = label
        chain = chain.rstrip(";")
        video = os.path.join(tmp, "joined.mp4")
        run(["ffmpeg", "-y", "-loglevel", "error", *inputs, "-filter_complex", chain, "-map", f"[{prev}]",
             "-t", f"{total:.3f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", video])
    # sound: CC0 music if we can get it, otherwise silence (some apps expect an audio track)
    track, track_name = (pick_music(tmp, seed) if music else (None, None))
    if track:
        start = rnd.choice([0, 0, 4, 8])
        audio_in = ["-ss", str(start), "-i", track]
        af = f"[1:a]atrim=0:{total:.3f},asetpts=PTS-STARTPTS,afade=t=in:st=0:d=0.4,afade=t=out:st={max(0, total - 1.2):.3f}:d=1.2,volume=0.85,aresample=44100[a]"
    else:
        audio_in = ["-f", "lavfi", "-t", f"{total:.3f}", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100"]
        af = "[1:a]anull[a]"
    run(["ffmpeg", "-y", "-loglevel", "error", "-i", video, *audio_in, "-filter_complex", af, "-map", "0:v", "-map", "[a]",
         "-t", f"{total:.3f}", "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-profile:v", "high", "-level", "4.1",
         "-pix_fmt", "yuv420p", "-r", str(FPS), "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-movflags", "+faststart", out_mp4])
    # cover = the first slide on its 9:16 background (no motion)
    run(["ffmpeg", "-y", "-loglevel", "error", "-ss", "0.05", "-i", out_mp4, "-frames:v", "1", "-q:v", "3", out_cover])
    info = probe(out_mp4)
    problems = []
    if not (4 <= info["duration"] <= 90): problems.append(f"length {info['duration']:.1f}s is outside 4-90 s")
    if (info["width"], info["height"]) != (W, H): problems.append(f"size is {info['width']}x{info['height']}, not {W}x{H}")
    if info["codec"] != "h264": problems.append("not H.264")
    if not info["has_audio"]: problems.append("no audio track")
    if info["bytes"] > 95 * 1024 * 1024: problems.append("file is over 95 MB")
    if problems:
        raise RuntimeError("the reel failed its checks: " + "; ".join(problems))
    return {**info, "slides": n, "music": track_name or "none (silent)", "music_license": "CC0 1.0 (FreePD.com)" if track else None, "ok": True}


def make_frames(video_path, workdir):
    info = probe(video_path)
    d = max(0.5, info["duration"])
    paths = []
    for i in range(6):
        t = d * (i + 0.5) / 6
        p = os.path.join(workdir, f"f{i}.jpg")
        run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{t:.2f}", "-i", video_path, "-frames:v", "1", "-vf", "scale=540:-2", "-q:v", "4", p])
        paths.append(p)
    sheet = os.path.join(workdir, "sheet.jpg")
    run(["ffmpeg", "-y", "-loglevel", "error", "-i", os.path.join(workdir, "f%d.jpg"), "-vf", "scale=360:-2,tile=3x2:padding=6:color=white", "-frames:v", "1", "-q:v", "4", sheet])
    return paths, sheet, info["duration"]


# ---------- job loop ----------
def do_job(r):
    job = r["job"]
    work = tempfile.mkdtemp(prefix="cz-")
    try:
        if job["kind"] == "frames":
            src = fetch(r["asset"]["url"], os.path.join(work, "in.mp4"), timeout=300)
            frames, sheet, dur = make_frames(src, work)
            for i, p in enumerate(frames):
                upload(r["upload"][f"f{i}"], p, "image/jpeg")
            upload(r["upload"]["sheet"], sheet, "image/jpeg")
            api({"action": "done", "job_id": job["id"], "ok": True, "frames": len(frames), "duration": dur})
            return
        post = r.get("post") or {}
        out, cover = os.path.join(work, "reel.mp4"), os.path.join(work, "cover.jpg")
        spec = r.get("reel")
        if spec and spec.get("engine") == "clip":   # a reel from the customer's own phone video
            from clip import render_clip
            src = fetch(spec["src"], os.path.join(work, "in" + (os.path.splitext(urllib.parse.urlparse(spec["src"]).path)[1] or ".mp4")), timeout=300)
            music_file, music_name = pick_music(work, r.get("music"))
            checks = render_clip(src, spec, out, cover, music_file=music_file, log=log)
            if music_name: checks["music"] = f"{music_name} ({(r.get('music') or {}).get('source', 'library')})"
            checks = {**checks, **{k: v for k, v in probe(out).items() if k != "duration"}}
            problems = [p for p, bad in (("wrong size", (checks["width"], checks["height"]) != (W, H)), ("not H.264", checks["codec"] != "h264"), ("no sound", not checks["has_audio"]), ("file is too large", checks["bytes"] > 95 * 1024 * 1024)) if bad]
            if problems: raise RuntimeError("the reel failed its checks: " + "; ".join(problems))
            checks["ok"] = True
            upload(r["upload"]["video"], out, "video/mp4"); upload(r["upload"]["cover"], cover, "image/jpeg")
            api({"action": "done", "job_id": job["id"], "ok": True, "checks": checks}); log("done", job["id"], f"{checks['duration']:.1f}s clip")
            return
        if not spec or not (spec.get("slides") or (spec.get("engine") == "showcase" and (spec.get("storyboard") or {}).get("scenes"))):
            raise RuntimeError("the server sent nothing to animate for this video")
        from render import render_reel
        # on YouTube the Instagram handle means nothing: point viewers to the website instead
        if job["kind"] == "yt_video" and isinstance(spec.get("brand"), dict):
            spec["brand"] = {**spec["brand"], "handle": ""}
            if not spec["brand"].get("site"): spec["brand"]["site"] = "crawliz.com" if "crawliz" in str(spec["brand"].get("name", "")).lower() else ""
        # each slide is animated piece by piece in a browser, with music made for this reel at the same tempo
        seed = spec.get("seed") if isinstance(spec.get("seed"), int) else int(job["id"].replace("-", "")[:8], 16)
        # YouTube videos carry a voiceover: one clip per scene, downloaded here and laid under the scenes
        voice_files = None
        if spec.get("voice"):
            voice_files = []
            for i, v in enumerate(spec["voice"]):
                voice_files.append(fetch(v["url"], os.path.join(work, f"v{i}.wav"), timeout=120) if v and v.get("url") else None)
        music_file, music_name = pick_music(work, r.get("music"))
        checks = render_reel(spec, out, cover, seed=seed, log=log, voice_files=voice_files, music_file=music_file,
                             music_name=f"{music_name} ({(r.get('music') or {}).get('source', 'library')})" if music_name else None)
        checks = {**checks, **{k: v for k, v in probe(out).items() if k != "duration"}}
        problems = []
        land = spec.get("aspect") == "16:9"
        longest = 900 if job["kind"] == "yt_video" else 90
        if not (4 <= checks["duration"] <= longest): problems.append(f"length {checks['duration']:.1f}s is outside 4-{longest} s")
        if (checks["width"], checks["height"]) != ((1920, 1080) if land else (W, H)): problems.append("wrong size")
        if checks["codec"] != "h264": problems.append("not H.264")
        if not checks["has_audio"]: problems.append("no music track")
        if checks["bytes"] > (480 if land else 95) * 1024 * 1024: problems.append("file is too large")
        if problems:
            raise RuntimeError("the reel failed its checks: " + "; ".join(problems))
        checks["ok"] = True
        upload(r["upload"]["video"], out, "video/mp4")
        upload(r["upload"]["cover"], cover, "image/jpeg")
        api({"action": "done", "job_id": job["id"], "ok": True, "checks": checks})
        log("done", job["id"], f"{checks['duration']:.1f}s", checks["music"])
    except Exception as e:
        log("failed", job.get("id"), str(e)[:300])
        try:
            api({"action": "done", "job_id": job["id"], "ok": False, "error": str(e)[:900]})
        except Exception as e2:
            log("couldn't report the failure:", e2)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def main():
    if len(sys.argv) > 2 and sys.argv[1] == "--local":
        args = sys.argv[2:]
        out = args[args.index("--out") + 1] if "--out" in args else "reel.mp4"
        imgs = [a for a in args if a not in ("--out", out)]
        print(json.dumps(make_reel(imgs, out, out.rsplit(".", 1)[0] + "-cover.jpg", seed="local", music="--no-music" not in args), indent=2))
        return
    start = time.time()
    done = 0
    while time.time() - start < BUDGET_SECONDS:
        r = api({"action": "next"})
        if not r.get("job"):
            break
        log("job", r["job"]["id"], r["job"]["kind"])
        do_job(r)
        done += 1
    log(f"finished: {done} job(s)")


if __name__ == "__main__":
    main()
