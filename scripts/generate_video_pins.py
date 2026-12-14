"""
Nook & Clever — 7-Second Editorial Video Pin Generator (1080x1920 MP4, 30fps)
Combines Playwright transparent typography overlays with FFmpeg smooth Ken Burns
slow-zoom motion on sunlit DIY photography — built for the Pinterest Video Pin algorithm.
Outputs:
  - output/videos/<slug>__video_pin.mp4
  - output/pinterest_video_schedule.csv
"""

from __future__ import annotations

import argparse
import csv
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
CONTENT_DIR = ROOT / "content" / "projects"
TEMPLATES_DIR = ROOT / "templates" / "pins"
OUTPUT_DIR = ROOT / "output"
VIDEOS_DIR = OUTPUT_DIR / "videos"


def load_json(path: Path):
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def render_video_pin(hero_img: Path, overlay_png: Path, out_mp4: Path, duration_sec: int = 7) -> None:
    fps = 30
    total_frames = duration_sec * fps
    # Smooth slow Ken Burns zoom (1.0 -> 1.09) on 1080x1920 vertical canvas + gentle overlay fade-in at 0.35s
    filter_complex = (
        f"[0:v]scale=1400:2488:force_original_aspect_ratio=increase,crop=1400:2488,"
        f"zoompan=z='min(zoom+0.00045,1.09)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
        f"d={total_frames}:s=1080x1920:fps={fps},format=rgba[bg];"
        f"[1:v]format=rgba,fade=t=in:st=0.35:d=0.6:alpha=1[ov];"
        f"[bg][ov]overlay=0:0:shortest=1,format=yuv420p[v]"
    )
    cmd = [
        "ffmpeg", "-y",
        "-loop", "1", "-t", str(duration_sec), "-i", str(hero_img),
        "-loop", "1", "-t", str(duration_sec), "-i", str(overlay_png),
        "-filter_complex", filter_complex,
        "-map", "[v]",
        "-c:v", "libx264", "-preset", "medium", "-crf", "22",
        "-movflags", "+faststart",
        "-t", str(duration_sec),
        str(out_mp4),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"FFmpeg failed for {out_mp4.name}: {res.stderr[-400:]}")


def generate_video_pins(only_slug: str | None = None, duration_sec: int = 7) -> None:
    if not shutil.which("ffmpeg"):
        raise RuntimeError("FFmpeg not found in PATH. Install ffmpeg to generate Video Pins.")

    brand = load_json(CONFIG_DIR / "brand.json")
    boards = load_json(CONFIG_DIR / "boards.json")
    board_map = {b["id"]: b for b in boards}
    site_url = brand["site_url"].rstrip("/")

    projects = [load_json(p) for p in sorted(CONTENT_DIR.glob("*.json"))]
    if only_slug:
        projects = [p for p in projects if p["slug"] == only_slug]

    VIDEOS_DIR.mkdir(parents=True, exist_ok=True)
    env = Environment(
        loader=FileSystemLoader(str(TEMPLATES_DIR)),
        autoescape=select_autoescape(["html"]),
    )
    tpl = env.get_template("video_overlay.html")

    rows = []
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp = Path(tmp_dir)
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={"width": 1080, "height": 1920})

            for proj in projects:
                variants = proj.get("pin_variants", [])
                if not variants:
                    continue
                v = variants[0]
                board = board_map[proj["board_id"]]
                hero_img = (ROOT / proj["hero_image"]).resolve()
                if not hero_img.exists():
                    continue

                html = tpl.render(
                    brand=brand,
                    project=proj,
                    variant=v,
                    accent_color=board.get("accent_color", "#486557"),
                )
                page.set_content(html, wait_until="networkidle")
                page.evaluate("document.fonts ? document.fonts.ready : Promise.resolve()")

                overlay_png = tmp / f"{proj['slug']}_overlay.png"
                page.screenshot(path=str(overlay_png), type="png", omit_background=True)

                out_mp4 = VIDEOS_DIR / f"{proj['slug']}__video_pin.mp4"
                render_video_pin(hero_img, overlay_png, out_mp4, duration_sec=duration_sec)
                size_mb = round(out_mp4.stat().st_size / (1024 * 1024), 2)
                print(f"[video_pins] Rendered {out_mp4.name} ({size_mb} MB, {duration_sec}s 1080x1920)")

                rows.append(
                    {
                        "board_name": board["name"],
                        "video_file": f"output/videos/{out_mp4.name}",
                        "duration_sec": duration_sec,
                        "pin_title": v["pin_title"],
                        "pin_description": v["pin_description"],
                        "destination_url": f"{site_url}/projects/{proj['slug']}.html",
                        "disable_similar_products_in_ui": "YES (uncheck Show similar products in Pinterest More Options)",
                    }
                )
            browser.close()

    csv_path = OUTPUT_DIR / "pinterest_video_schedule.csv"
    if rows:
        with csv_path.open("w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            writer.writeheader()
            writer.writerows(rows)
    print(f"[video_pins] Done! {len(rows)} Video Pins saved in {VIDEOS_DIR} -> {csv_path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Generate 7-second 1080x1920 Pinterest Video Pins.")
    parser.add_argument("--slug", type=str, default=None, help="Generate video only for one project slug.")
    parser.add_argument("--duration", type=int, default=7, help="Video duration in seconds (default 7).")
    args = parser.parse_args()
    generate_video_pins(only_slug=args.slug, duration_sec=args.duration)
