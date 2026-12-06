# Crawliz video worker

Makes Crawliz reels on GitHub Actions (free for public repositories).

- Every 10 minutes `Render videos` asks the Crawliz server for queued jobs and renders them with ffmpeg:
  - **post_reel**: an approved post becomes a 9:16 reel (gentle zoom/pan per slide, soft transitions, CC0 music from FreePD.com).
  - **frames**: an uploaded screen recording becomes 6 preview frames + a contact sheet.
- No secrets live here. The worker proves who it is with GitHub's signed identity token (OIDC, audience `crawliz-video`); the server only accepts tokens from this repository.
- Test locally: `python3 worker.py --local slide1.png slide2.png --out reel.mp4`

Music: CC0 1.0 public domain tracks from https://freepd.com (free for commercial use, no attribution required).
