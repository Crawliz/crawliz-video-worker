# Crawliz video worker

Makes Crawliz reels on GitHub Actions (free for public repositories).

- Every 10 minutes `Render videos` asks the Crawliz server for queued jobs and renders them with ffmpeg:
  - **post_reel**: an approved post becomes a 9:16 reel (gentle zoom/pan per slide, soft transitions, CC0 music from FreePD.com).
  - **frames**: an uploaded screen recording becomes 6 preview frames + a contact sheet.
- No secrets live here. The worker proves who it is with GitHub's signed identity token (OIDC, audience `crawliz-video`); the server only accepts tokens from this repository.
- Test locally: `python3 worker.py --local slide1.png slide2.png --out reel.mp4`

- **showcase**: a product's real, analysed screenshots become a 9:16 product video (motion/showcase.html): the camera moves to the parts that matter, highlights with labels, pointer clicks, word-by-word captions, intro and outro in the brand's colours, sound effects (sfx.py). The storyboard comes from the Crawliz server.

Music: a track from Crawliz's own music library (table music_tracks, files in Crawliz storage), picked by the server per video (the storyboard's mood if possible, never one the brand heard in its last 4 videos). If the library is empty or the download fails, music.py generates music so a video is never silent. (The old FreePD links stopped working on 22 Dec 2026.)
