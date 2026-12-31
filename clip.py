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


END = 2.4  # seconds of end card after the clip (call to action, logo, website)


def _chunks(words):
    """caption pieces: 1-3 words, broken at pauses, each shown while it is said"""
    out, cur = [], []
    for w in words or []:
        if cur and (len(cur) >= 3 or w["s"] - cur[-1]["e"] > 0.35 or len(" ".join(x["w"] for x in cur + [w])) > 20):
            out.append(cur); cur = []
        cur.append(w)
    if cur: out.append(cur)
    res = []
    for i, c in enumerate(out):
        s, e = c[0]["s"], c[-1]["e"]
        if i + 1 < len(out) and out[i + 1][0]["s"] - e < 0.3: e = out[i + 1][0]["s"]
        res.append({"text": " ".join(x["w"] for x in c), "s": max(0.0, s), "e": max(s + 0.25, e)})
    return res


def _overlays(spec, tmp):
    """everything drawn on top, as transparent 1080x1920 PNGs drawn in a browser in the brand's colours:
    hook, brand mark, captions, end card and the cover design"""
    from playwright.sync_api import sync_playwright
    c = (spec.get("brand") or {}).get("colors") or {}
    primary = c.get("primary") or "#6040ff"
    hook, cta = html.escape(spec.get("hook") or ""), html.escape(spec.get("cta") or "Follow for more")
    site = html.escape(spec.get("site") or "")
    brand = html.escape((spec.get("brand") or {}).get("name") or "")
    logo = (spec.get("brand") or {}).get("logo") or ""
    talk = bool(spec.get("talk"))
    # the customer's own logo only; with no logo, the brand name in plain text (a logo is never drawn or invented)
    logo_img = (lambda cls: f'<img class="{cls}" src="{html.escape(logo)}" onerror="this.remove()">' if logo.startswith("http") else (f'<b class="{cls} nm">{brand}</b>' if brand and cls != "lg" else ""))
    page_html = lambda body: f"""<html><head><link href="https://fonts.googleapis.com/css2?family=Bricolage+Grotesque:wght@800&family=Inter:wght@700;800&display=block" rel="stylesheet">
<style>html,body{{margin:0;background:transparent}}#s{{position:relative;width:{W}px;height:{H}px;overflow:hidden}}
.hook{{position:absolute;left:70px;right:70px;top:300px;text-align:center}}
.talk .hook{{top:auto;bottom:640px}}
.hook span{{display:inline;font:800 92px/1.12 'Bricolage Grotesque',Inter,sans-serif;color:#fff;background:rgba(10,8,24,.72);box-decoration-break:clone;-webkit-box-decoration-break:clone;padding:6px 22px;border-radius:18px;letter-spacing:-.02em}}
.talk .hook span{{font-size:76px;background:{primary}}}
.cap{{position:absolute;left:60px;right:60px;bottom:440px;text-align:center;font:800 68px/1.15 Inter,sans-serif;color:#fff;letter-spacing:-.01em;
  -webkit-text-stroke:10px rgba(0,0,0,.85);paint-order:stroke fill;text-shadow:0 6px 18px rgba(0,0,0,.45)}}
.mark{{position:absolute;left:60px;top:110px;display:flex;align-items:center;gap:18px}}
.mark img{{width:88px;height:88px;border-radius:50%;object-fit:cover;background:#fff;border:4px solid #fff;box-shadow:0 8px 24px rgba(0,0,0,.3)}}
.mark .nm,.covlogo.nm{{width:auto;height:auto;border:0;border-radius:999px;padding:14px 24px;font:800 32px/1 Inter,sans-serif;color:#fff;background:{primary};box-shadow:0 8px 24px rgba(0,0,0,.3)}}
.mark span{{font:700 30px/1 Inter,sans-serif;color:#fff;background:rgba(10,8,24,.62);padding:14px 22px;border-radius:999px}}
.end{{position:absolute;inset:0;background:linear-gradient(180deg,rgba(10,8,24,.55),rgba(10,8,24,.88));display:flex;flex-direction:column;align-items:center;justify-content:center;gap:44px;text-align:center}}
.end .lg{{width:230px;height:230px;border-radius:50%;object-fit:cover;background:#fff;border:8px solid #fff;box-shadow:0 20px 60px rgba(0,0,0,.4)}}
.end .bn{{font:800 64px/1 'Bricolage Grotesque',Inter,sans-serif;color:#fff}}
.end .ct{{font:800 62px/1.1 Inter,sans-serif;color:#fff;background:{primary};padding:38px 60px;border-radius:999px;max-width:900px;box-shadow:0 24px 60px rgba(0,0,0,.4)}}
.end .st{{font:700 44px/1 Inter,sans-serif;color:rgba(255,255,255,.92)}}
.cov{{position:absolute;left:60px;right:60px;bottom:330px;text-align:left}}
.cov span{{display:inline;font:800 108px/1.08 'Bricolage Grotesque',Inter,sans-serif;color:#fff;background:{primary};box-decoration-break:clone;-webkit-box-decoration-break:clone;padding:8px 26px;border-radius:22px;letter-spacing:-.02em}}
.covshade{{position:absolute;left:0;right:0;bottom:0;height:900px;background:linear-gradient(180deg,rgba(0,0,0,0),rgba(0,0,0,.55))}}
.band .covshade{{display:none}}
.band .cov{{left:0;right:0;bottom:240px;padding:46px 60px;background:{primary}}}
.band .cov span{{background:none;padding:0;font-size:116px;line-height:1.02}}
.outline .cov{{text-align:center}}
.outline .cov span{{background:none;padding:0;font-size:124px;line-height:1.02;-webkit-text-stroke:14px rgba(0,0,0,.9);paint-order:stroke fill;text-shadow:0 10px 30px rgba(0,0,0,.5)}}
.covlogo{{position:absolute;left:60px;top:300px;width:110px;height:110px;border-radius:50%;object-fit:cover;background:#fff;border:5px solid #fff;box-shadow:0 10px 30px rgba(0,0,0,.35)}}</style></head>
<body><div id="s" class="{'talk' if talk else ''}">{body}</div></body></html>"""
    mark = ""
    if spec.get("ai"):
        mark = '<div class="mark">' + logo_img("") + '<span>Made with AI</span></div>'
    pieces = [("hook", f'<div class="hook"><span>{hook}</span></div>' if hook else ""), ("mark", mark),
              ("end", f'<div class="end">{logo_img("lg")}<div class="bn">{brand}</div><div class="ct">{cta}</div>' + (f'<div class="st">{site}</div>' if site else "") + "</div>"),
              ("cover", f'<div class="{html.escape(spec.get("cover_style") or "block")}" style="position:absolute;inset:0"><div class="covshade"></div>' + logo_img("covlogo") + (f'<div class="cov"><span>{hook}</span></div>' if hook else "") + "</div>")]
    caps = _chunks(spec.get("words"))
    for i, ch in enumerate(caps):
        pieces.append((f"cap{i}", f'<div class="cap">{html.escape(ch["text"])}</div>'))
    out = {"caps": caps}
    with sync_playwright() as p:
        exe = next((x for x in (os.environ.get("CHROME_PATH"), "/usr/bin/google-chrome", "/usr/bin/chromium") if x and os.path.exists(x)), None)
        b = p.chromium.launch(**({"executable_path": exe} if exe else {}))
        pg = b.new_page(viewport={"width": W, "height": H})
        for name, body in pieces:
            pg.set_content(page_html(body)); pg.evaluate("() => document.fonts.ready")
            pg.wait_for_timeout(1500 if name in ("mark", "end", "cover") else 120)
            path = os.path.join(tmp, f"{name}.png"); pg.screenshot(path=path, omit_background=True); out[name] = path
        b.close()
    return out


def render_clip(src, spec, out_mp4, out_cover, music_file=None, log=print):
    tmp = os.path.dirname(os.path.abspath(out_mp4))
    info = _probe(src)
    if info["duration"] < 4:
        raise RuntimeError("the video is shorter than 4 seconds")
    talk = bool(spec.get("talk"))
    start = 0.0 if talk else max(0.0, min(float(spec.get("start") or 0), info["duration"] - 4))
    dur = max(4.0, min(float(spec.get("dur") or 15), 30.0, info["duration"] - start))
    total = dur + END
    ov = _overlays(spec, tmp)
    caps = ov["caps"]
    tall = info["h"] and info["w"] / info["h"] < 0.75
    # picture: a tall clip fills the frame; anything wider sits on a blurred, darkened copy of itself
    fit = f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps={FPS},setsar=1"
    if tall:
        pic = lambda tag, extra="": f"[0:v]trim=start={start}:duration={dur},setpts=PTS-STARTPTS,{fit}{extra}[{tag}]"
    else:
        pic = lambda tag, extra="": (f"[0:v]trim=start={start}:duration={dur},setpts=PTS-STARTPTS,fps={FPS},split[a{tag}][b{tag}];"
              f"[a{tag}]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=30:2,eq=brightness=-0.12[bg{tag}];"
              f"[b{tag}]scale={W}:-2[fg{tag}];[bg{tag}][fg{tag}]overlay=(W-w)/2:(H-h)/2,setsar=1{extra}[{tag}]")
    # the last frame is held for the end card
    zoom = f",scale=w='trunc({W}*(1+0.07*t/{dur:.2f})/2)*2':h=-2:eval=frame,crop={W}:{H}" if talk else ""
    vf = pic("base", f"{zoom},tpad=stop_mode=clone:stop_duration={END}")
    # inputs: 0 clip, 1 hook, 2 mark, 3 end card, 4 music, 5.. captions
    vf += f";[base][1:v]overlay=0:0:enable='lt(t,2.8)'[v1];[v1][2:v]overlay=0:0:enable='lt(t,{dur:.2f})'[v2]"
    last = "v2"
    for i, ch in enumerate(caps):
        if ch["s"] >= dur: break
        # in a talking reel the hook sits above the captions; elsewhere captions start once the hook is gone if they'd collide
        vf += f";[{last}][{5 + i}:v]overlay=0:0:enable='between(t,{ch['s']:.2f},{min(ch['e'], dur):.2f})'[c{i}]"; last = f"c{i}"
    vf += f";[{last}][3:v]overlay=0:0:enable='gte(t,{dur:.2f})'[v]"
    label = os.path.basename(music_file) if music_file else None
    if not music_file and not talk:
        music_file = os.path.join(tmp, "music.wav")
        m = make_music(total + 1, music_file, bpm=104, seed=int(start * 1000) % 97)
        label = f"Crawliz original ({m['key']} major, 104 BPM)"
    if talk:
        # a talking presenter: her voice alone, then a soft quiet end card (no music under the voice)
        music_file = music_file or os.path.join(tmp, "silence.wav")
        if not os.path.exists(music_file): _run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-t", "1", music_file])
        label = "none (presenter's own voice)"
    inputs = ["-i", src, "-loop", "1", "-i", ov["hook"], "-loop", "1", "-i", ov["mark"], "-loop", "1", "-i", ov["end"], "-stream_loop", "-1", "-i", music_file]
    for i in range(len(caps)): inputs += ["-loop", "1", "-i", ov[f"cap{i}"]]
    fade = f"afade=t=in:d=0.3,afade=t=out:st={max(0, total - 1.0):.2f}:d=1.0"
    if info["audio"] and talk:
        af = f"[0:a]atrim=start={start}:duration={dur},asetpts=PTS-STARTPTS,aresample=44100,apad=whole_dur={total:.2f},{fade}[aout]"
    elif info["audio"]:
        af = (f"[0:a]atrim=start={start}:duration={dur},asetpts=PTS-STARTPTS,aresample=44100,apad=whole_dur={total:.2f}[own];"
              f"[4:a]atrim=duration={total:.2f},asetpts=PTS-STARTPTS,aresample=44100,volume=0.16[mus];[own][mus]amix=inputs=2:duration=first:normalize=0,{fade}[aout]")
    else:
        af = f"[4:a]atrim=duration={total:.2f},asetpts=PTS-STARTPTS,aresample=44100,volume=0.8,{fade}[aout]"
    _run(["ffmpeg", "-y", "-loglevel", "error", *inputs, "-filter_complex", vf + ";" + af, "-map", "[v]", "-map", "[aout]",
          "-t", f"{total:.2f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-maxrate", "8M", "-bufsize", "16M", "-pix_fmt", "yuv420p",
          "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out_mp4])
    # cover: the best frame (chosen by Claude from the contact sheet), with the hook big and the logo, inside the grid's middle 3:4
    ct = spec.get("cover_t")
    ct = min(max(0.3, float(ct)), dur - 0.2) if ct is not None else min(1.0, dur / 3)
    if spec.get("cover_src"):  # a presenter reel: its scene still (smiling, eyes open, same look as the video)
        try:
            import urllib.request
            still = os.path.join(tmp, "cover_still.img")
            urllib.request.urlretrieve(spec["cover_src"], still)
            _run(["ffmpeg", "-y", "-loglevel", "error", "-i", still, "-loop", "1", "-i", ov["cover"], "-filter_complex",
                  f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1[f];[f][1:v]overlay=0:0[o]", "-map", "[o]", "-frames:v", "1", "-q:v", "2", out_cover])
            log("cover from the scene still")
            return {"engine": "clip-v2", "duration": round(total, 2), "music": label, "voice": bool(info["audio"]), "captions": len(caps), "end_card": True, "cover": "still"}
        except Exception as e:
            log(f"scene still unavailable ({e}); cover from a frame")
    _run(["ffmpeg", "-y", "-loglevel", "error", "-i", src, "-loop", "1", "-i", ov["cover"], "-filter_complex",
          pic("f").replace("[0:v]trim=start=" + str(start), f"[0:v]trim=start={start + ct:.2f}") + ";[f][1:v]overlay=0:0[o]", "-map", "[o]", "-frames:v", "1", "-q:v", "2", out_cover])
    checks = {"engine": "clip-v2", "duration": round(total, 2), "music": label, "voice": bool(info["audio"]), "captions": len(caps), "end_card": True, "cover_t": round(ct, 2)}
    if talk and not caps:
        checks["warning"] = "talking reel without captions (no word timings)"
    log(f"clip reel {dur:.1f}s + {END}s end card from {start:.1f}s ({'tall' if tall else 'wide'}, {len(caps)} captions, {label})")
    return checks
