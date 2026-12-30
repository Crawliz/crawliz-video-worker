"""Reels from the customer's OWN phone videos (Phase 2, 30 Dec 2026).

render_clip(src, spec, out_mp4, out_cover, music_file, log) -> checks dict
spec = {"engine": "clip", "start": s, "dur": s, "hook": "≤6 words", "cta": "≤28 chars", "brand": {name, colors, ...}}
The clip is trimmed (4-30 s), fitted to 1080x1920 (a tall video fills the frame; a wide one sits on a blurred copy of itself),
the hook shows for the first 3 s and the call to action for the last 2.5 s, and their own sound is kept with music underneath
(music alone when the clip is silent). Nothing in the picture itself is changed. Cover = an early frame with the hook.
"""
import json, os, subprocess, html
from music import make_music

W, H, FPS = 1080, 1920, 30


def _run(cmd):
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError((p.stderr or p.stdout)[-400:])
    return p.stdout


def _probe(path):
    out = json.loads(_run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", path]))
    v = next((s for s in out["streams"] if s["codec_type"] == "video"), {})
    a = next((s for s in out["streams"] if s["codec_type"] == "audio"), None)
    rot = 0
    for sd in v.get("side_data_list", []) or []:
        if "rotation" in sd: rot = abs(int(sd["rotation"]))
    w, h = v.get("width") or 0, v.get("height") or 0
    if rot in (90, 270): w, h = h, w
    return {"duration": float(out["format"].get("duration", 0)), "w": w, "h": h, "audio": a is not None}


def _overlays(spec, tmp):
    """hook (top) and call-to-action (bottom) as transparent 1080x1920 PNGs, drawn in a browser in the brand's colours"""
    from playwright.sync_api import sync_playwright
    c = (spec.get("brand") or {}).get("colors") or {}
    primary = c.get("primary") or "#6040ff"
    hook, cta = html.escape(spec.get("hook") or ""), html.escape(spec.get("cta") or "")
    logo = (spec.get("brand") or {}).get("logo") or ""
    # AI-made clips (Muse): the brand's real logo and a "Made with AI" tag stay on screen the whole time (India's AI-content rules)
    mark = ""
    if spec.get("ai"):
        mark = '<div class="mark">' + (f'<img src="{html.escape(logo)}" onerror="this.remove()">' if logo.startswith("http") else "") + '<span>Made with AI</span></div>' 
    page_html = lambda body: f"""<html><head><link href="https://fonts.googleapis.com/css2?family=Bricolage+Grotesque:wght@800&family=Inter:wght@700&display=block" rel="stylesheet">
<style>html,body{{margin:0;background:transparent}}#s{{position:relative;width:{W}px;height:{H}px}}
.hook{{position:absolute;left:70px;right:70px;top:300px;text-align:center}}
.hook span{{display:inline;font:800 92px/1.12 'Bricolage Grotesque',Inter,sans-serif;color:#fff;background:rgba(10,8,24,.72);box-decoration-break:clone;-webkit-box-decoration-break:clone;padding:6px 22px;border-radius:18px;letter-spacing:-.02em}}
.cta{{position:absolute;left:0;right:0;bottom:330px;text-align:center}}
.mark{{position:absolute;left:60px;top:110px;display:flex;align-items:center;gap:18px}}
.mark img{{width:88px;height:88px;border-radius:50%;object-fit:cover;background:#fff;border:4px solid #fff;box-shadow:0 8px 24px rgba(0,0,0,.3)}}
.mark span{{font:700 30px/1 Inter,sans-serif;color:#fff;background:rgba(10,8,24,.62);padding:14px 22px;border-radius:999px}}
.cta span{{display:inline-block;font:700 46px/1 Inter,sans-serif;color:#fff;background:{primary};padding:28px 44px;border-radius:999px;box-shadow:0 18px 40px rgba(0,0,0,.35)}}</style></head>
<body><div id="s">{body}</div></body></html>"""
    out = {}
    with sync_playwright() as p:
        exe = next((x for x in (os.environ.get("CHROME_PATH"), "/usr/bin/google-chrome", "/usr/bin/chromium") if x and os.path.exists(x)), None)
        b = p.chromium.launch(**({"executable_path": exe} if exe else {}))
        pg = b.new_page(viewport={"width": W, "height": H})
        for name, body in (("hook", f'<div class="hook"><span>{hook}</span></div>' if hook else ""), ("cta", f'<div class="cta"><span>{cta}</span></div>' if cta else ""), ("mark", mark)):
            pg.set_content(page_html(body)); pg.evaluate("() => document.fonts.ready"); pg.wait_for_timeout(300 if name != "mark" else 1500)
            path = os.path.join(tmp, f"{name}.png"); pg.screenshot(path=path, omit_background=True); out[name] = path
        b.close()
    return out


def render_clip(src, spec, out_mp4, out_cover, music_file=None, log=print):
    tmp = os.path.dirname(os.path.abspath(out_mp4))
    info = _probe(src)
    if info["duration"] < 4:
        raise RuntimeError("the video is shorter than 4 seconds")
    start = max(0.0, min(float(spec.get("start") or 0), info["duration"] - 4))
    dur = max(4.0, min(float(spec.get("dur") or 15), 30.0, info["duration"] - start))
    ov = _overlays(spec, tmp)
    tall = info["h"] and info["w"] / info["h"] < 0.75
    # picture: a tall clip fills the frame; anything wider sits on a blurred, darkened copy of itself
    if tall:
        vf = f"[0:v]trim=start={start}:duration={dur},setpts=PTS-STARTPTS,scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps={FPS},setsar=1[base]"
    else:
        vf = (f"[0:v]trim=start={start}:duration={dur},setpts=PTS-STARTPTS,fps={FPS},split[a][b];"
              f"[a]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=30:2,eq=brightness=-0.12[bg];"
              f"[b]scale={W}:-2[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1[base]")
    vf += f";[base][1:v]overlay=0:0:enable='lt(t,3.2)'[v1];[v1][2:v]overlay=0:0:enable='gt(t,{max(0, dur - 2.5):.2f})'[v2];[v2][4:v]overlay=0:0[v]"
    # sound: their own sound with music quietly underneath; music alone when the clip is silent
    label = os.path.basename(music_file) if music_file else None
    if not music_file:
        music_file = os.path.join(tmp, "music.wav")
        m = make_music(dur + 1, music_file, bpm=104, seed=int(start * 1000) % 97)
        label = f"Crawliz original ({m['key']} major, 104 BPM)"
    inputs = ["-i", src, "-loop", "1", "-i", ov["hook"], "-loop", "1", "-i", ov["cta"], "-stream_loop", "-1", "-i", music_file, "-loop", "1", "-i", ov["mark"]]
    fade = f"afade=t=in:d=0.6,afade=t=out:st={max(0, dur - 1.2):.2f}:d=1.2"
    if info["audio"]:
        af = (f"[0:a]atrim=start={start}:duration={dur},asetpts=PTS-STARTPTS,aresample=44100[own];"
              f"[3:a]atrim=duration={dur},asetpts=PTS-STARTPTS,aresample=44100,volume=0.16[mus];[own][mus]amix=inputs=2:duration=first:normalize=0,{fade}[aout]")
    else:
        af = f"[3:a]atrim=duration={dur},asetpts=PTS-STARTPTS,aresample=44100,volume=0.8,{fade}[aout]"
    _run(["ffmpeg", "-y", "-loglevel", "error", *inputs, "-filter_complex", vf + ";" + af, "-map", "[v]", "-map", "[aout]",
          "-t", f"{dur:.2f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-maxrate", "8M", "-bufsize", "16M", "-pix_fmt", "yuv420p",
          "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out_mp4])
    # cover: an early frame with the hook on it (the grid shows the middle 3:4, where the hook sits)
    _run(["ffmpeg", "-y", "-loglevel", "error", "-ss", "0.9", "-i", out_mp4, "-frames:v", "1", "-q:v", "3", out_cover])
    log(f"clip reel {dur:.1f}s from {start:.1f}s ({'tall' if tall else 'wide'} source, {'own sound + music' if info['audio'] else 'music'})")
    return {"engine": "clip-v1", "duration": dur, "music": label, "voice": bool(info["audio"])}
