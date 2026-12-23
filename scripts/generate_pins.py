"""
Nook & Clever Multi-Template Pin Studio
Renders varied, editorial-grade Pinterest pins (1000x1500 default or 1080x1920 via --tall)
from HTML/CSS templates using Playwright Chromium, and exports an anti-ban spaced
Pinterest scheduling CSV (output/pinterest_schedule.csv).
"""

from __future__ import annotations

import argparse
import base64
import csv
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.build_site import (
    load_direct_amazon_overrides,
    resolve_amazon_url,
    resolve_supply_icon,
)
CONFIG_DIR = ROOT / "config"
CONTENT_DIR = ROOT / "content" / "projects"
TEMPLATES_DIR = ROOT / "templates" / "pins"
OUTPUT_DIR = ROOT / "output"
PINS_DIR = OUTPUT_DIR / "pins"


def load_json(path: Path):
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def file_to_data_uri(path: Path) -> str:
    ext = path.suffix.lower().lstrip(".")
    if ext == "svg":
        mime = "image/svg+xml"
    elif ext in ("jpg", "jpeg"):
        mime = "image/jpeg"
    else:
        mime = f"image/{ext}"
    b64 = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{b64}"


def trim_supply_label(name: str, limit: int = 38) -> str:
    txt = " ".join(str(name or "").split())
    if len(txt) <= limit:
        return txt
    cut = txt[:limit].rsplit(" ", 1)[0].rstrip(",;:-")
    return cut or txt[:limit]


def generate_pins(tall: bool = False, only_slug: str | None = None) -> None:
    brand = load_json(CONFIG_DIR / "brand.json")
    boards = load_json(CONFIG_DIR / "boards.json")
    board_map = {b["id"]: b for b in boards}

    dims = (
        brand["pinterest_safety"]["pin_dimensions_tall"]
        if tall
        else brand["pinterest_safety"]["pin_dimensions_default"]
    )
    width, height = int(dims["width"]), int(dims["height"])
    site_url = brand["site_url"].rstrip("/")

    projects = [load_json(p) for p in sorted(CONTENT_DIR.glob("*.json"))]
    if only_slug:
        projects = [p for p in projects if p["slug"] == only_slug]

    PINS_DIR.mkdir(parents=True, exist_ok=True)
    if not only_slug:
        for stale_png in PINS_DIR.glob("*.png"):
            stale_png.unlink()

    direct_overrides = load_direct_amazon_overrides()
    amazon_tag = brand["monetization"]["amazon_associates_tag"]
    env = Environment(
        loader=FileSystemLoader(str(TEMPLATES_DIR)),
        autoescape=select_autoescape(["html"]),
    )

    # Interleave variants across rounds so the same URL is spaced out safely (never back-to-back!)
    max_variants = max((len(p.get("pin_variants", [])) for p in projects), default=0)
    render_queue = []
    for round_idx in range(max_variants):
        for proj in projects:
            variants = proj.get("pin_variants", [])
            if round_idx < len(variants):
                render_queue.append((round_idx, proj, variants[round_idx]))

    schedule_rows = []
    peak_hours = brand["market"]["peak_posting_hours_est"]
    pins_per_day = brand["pinterest_safety"]["daily_fresh_pins_min"]  # Safe 3 fresh pins/day
    start_date = datetime.now() + timedelta(days=1)

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": width, "height": height})

        for idx, (round_idx, proj, variant) in enumerate(render_queue):
            tpl_name = variant["template"]
            tpl = env.get_template(f"{tpl_name}.html")
            board = board_map[proj["board_id"]]
            target_board = (
                board_map[proj["secondary_board_id"]]
                if round_idx == 2 and proj.get("secondary_board_id") in board_map
                else board
            )

            hero_path = (ROOT / proj["hero_image"]).resolve()
            detail_path = (ROOT / proj.get("detail_image", proj["hero_image"])).resolve()
            if not detail_path.exists():
                detail_path = hero_path
            checklist = variant.get("checklist_items") or [
                f"{s['name']} ({s['price']})" for s in proj.get("supplies", [])[:4]
            ]
            supply_cards = []
            for s in proj.get("supplies", [])[:4]:
                url, _, _ = resolve_amazon_url(s, amazon_tag, direct_overrides)
                img_rel, is_photo = resolve_supply_icon(s, url)
                img_abs = (ROOT / img_rel).resolve()
                supply_cards.append(
                    {
                        "name": s["name"],
                        "short_name": trim_supply_label(s["name"]),
                        "price": s.get("price", ""),
                        "image_uri": file_to_data_uri(img_abs),
                        "is_photo": is_photo,
                    }
                )
            problem_text = variant.get("problem_text") or (
                proj.get("mistakes_to_avoid", ["Buying bulky organizers without measuring first."])[0][:105]
            )
            solution_text = variant.get("solution_text") or (
                proj.get("why_it_works", "Use modular under-$50 renter-safe organizers built for small spaces.")[:105]
            )

            html = tpl.render(
                width=width,
                height=height,
                brand=brand,
                project=proj,
                variant=variant,
                board=target_board,
                accent_color=target_board.get("accent_color", "#C45D3E"),
                hero_uri=file_to_data_uri(hero_path),
                detail_uri=file_to_data_uri(detail_path),
                checklist_items=checklist[:4],
                supply_cards=supply_cards,
                problem_text=problem_text,
                solution_text=solution_text,
            )

            page.set_content(html, wait_until="networkidle")
            # Ensure web fonts finish painting when online
            page.evaluate("document.fonts ? document.fonts.ready : Promise.resolve()")

            out_name = f"{proj['slug']}__v{round_idx + 1}_{tpl_name}.png"
            out_path = PINS_DIR / out_name
            page.screenshot(path=str(out_path), type="png")

            day_offset = idx // pins_per_day
            slot_in_day = idx % pins_per_day
            pub_date = (start_date + timedelta(days=day_offset)).strftime("%Y-%m-%d")
            pub_time = peak_hours[slot_in_day % len(peak_hours)]

            schedule_rows.append(
                {
                    "scheduled_date_est": pub_date,
                    "scheduled_time_est": pub_time,
                    "board_name": target_board["name"],
                    "template": tpl_name,
                    "pin_image_file": f"output/pins/{out_name}",
                    "pin_title": variant["pin_title"],
                    "pin_description": variant["pin_description"],
                    "alt_text": variant["alt_text"],
                    "destination_url": f"{site_url}/projects/{proj['slug']}.html",
                    "dimensions": f"{width}x{height}",
                }
            )
            print(f"[pin_studio] Rendered {out_name} -> {target_board['short_label']} ({pub_date} {pub_time} EST)")

        browser.close()

    csv_path = OUTPUT_DIR / "pinterest_schedule.csv"
    if schedule_rows:
        with csv_path.open("w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=list(schedule_rows[0].keys()))
            writer.writeheader()
            writer.writerows(schedule_rows)

    print(f"[pin_studio] Done! {len(schedule_rows)} varied pins saved in {PINS_DIR}")
    print(f"[pin_studio] Safe posting schedule exported to {csv_path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Generate varied editorial Pinterest pins.")
    parser.add_argument("--tall", action="store_true", help="Render 1080x1920 instead of 1000x1500.")
    parser.add_argument("--slug", type=str, default=None, help="Generate pins only for one project slug.")
    args = parser.parse_args()
    generate_pins(tall=args.tall, only_slug=args.slug)
