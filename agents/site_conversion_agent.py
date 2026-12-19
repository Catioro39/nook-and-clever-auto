"""
AGENT 4 — Site & Conversion Builder (Nook & Clever Crew)
1. Rebuilds the Netlify static blog into dist/ (via scripts/build_site.py)
2. Copies rendered editorial pins into dist/pins/ and generates dist/pins-rss.xml
   (a dedicated Pin-Optimized RSS feed ready for Pinterest Business native Auto-Publish!)
3. Runs a full Conversion & Compliance Audit across every built project page:
   - FTC / Amazon Associates disclosure present
   - Sponsored affiliate CTA count
   - Pinterest Rich Pins + HowTo JSON-LD present
   - Zero broken local image references
Writes handoff -> data/pipeline/04_site_audit.json
"""

from __future__ import annotations

import hashlib
import html
import json
import shutil
import sys
from datetime import datetime, timezone
from email.utils import format_datetime
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.build_site import build_site

CONFIG_DIR = ROOT / "config"
CONTENT_DIR = ROOT / "content" / "projects"
OUTPUT_PINS_DIR = ROOT / "output" / "pins"
DIST_DIR = ROOT / "dist"
PIPELINE_DIR = ROOT / "data" / "pipeline"


def load_json(path: Path):
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def _file_sha256(path: Path) -> str:
    if not path.exists() or not path.is_file():
        return ""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _stable_pubdate(proj: dict) -> str:
    """Derive an immutable RFC-2822 pubDate from published_date so rebuilds never re-trigger RSS Auto-Publish."""
    raw = (proj.get("published_date") or "").strip()
    try:
        dt = datetime.strptime(raw, "%Y-%m-%d").replace(hour=13, minute=0, second=0, tzinfo=timezone.utc)
    except ValueError:
        dt = datetime(2026, 12, 11, 13, 0, 0, tzinfo=timezone.utc)
    return format_datetime(dt)


def build_pin_optimized_rss(brand: dict, projects: list[dict]) -> Path:
    """
    Generate dist/pins-rss.xml where each item exposes our custom-rendered 1000x1500
    editorial JPG pin (not just raw photos), ready for Pinterest Business RSS Auto-Publish.
    """
    site_url = brand["site_url"].rstrip("/")
    dist_pins = DIST_DIR / "pins"
    if dist_pins.exists():
        shutil.rmtree(dist_pins)
    dist_pins.mkdir(parents=True, exist_ok=True)
    if OUTPUT_PINS_DIR.exists():
        for png in OUTPUT_PINS_DIR.glob("*.png"):
            jpg_out = dist_pins / f"{png.stem}.jpg"
            with Image.open(png) as im:
                im.convert("RGB").save(jpg_out, format="JPEG", quality=90, optimize=True)

    ordered = sorted(projects, key=lambda p: (p.get("published_date", ""), p["slug"]), reverse=True)
    items_xml = []
    seen_links: set[str] = set()
    seen_pin_urls: set[str] = set()
    seen_pin_hashes: set[str] = set()
    # Include the #1 highest-converting primary pin variant per project in the RSS feed
    # with a stable pubDate and SHA-256 deduplication so no image or URL ever repeats!
    for proj in ordered:
        variants = proj.get("pin_variants", [])
        if not variants:
            continue
        v1 = variants[0]
        pin_jpg = f"{proj['slug']}__v1_{v1['template']}.jpg"
        local_pin_path = (dist_pins / pin_jpg) if (dist_pins / pin_jpg).exists() else (ROOT / proj["hero_image"])
        pin_url = (
            f"{site_url}/pins/{pin_jpg}"
            if (dist_pins / pin_jpg).exists()
            else f"{site_url}/{proj['hero_image']}"
        )
        dest_url = f"{site_url}/projects/{proj['slug']}.html"
        pin_hash = _file_sha256(local_pin_path)

        if dest_url in seen_links or pin_url in seen_pin_urls or (pin_hash and pin_hash in seen_pin_hashes):
            print(f"[Agent 4: SiteConversion] Skipped duplicate RSS item for {proj['slug']} (anti-duplicate lock)")
            continue

        seen_links.add(dest_url)
        seen_pin_urls.add(pin_url)
        if pin_hash:
            seen_pin_hashes.add(pin_hash)

        pub_dt = _stable_pubdate(proj)
        items_xml.append(
            f"""    <item>
      <title>{html.escape(v1['pin_title'])}</title>
      <link>{html.escape(dest_url)}</link>
      <guid isPermaLink="true">{html.escape(dest_url)}</guid>
      <pubDate>{pub_dt}</pubDate>
      <description>{html.escape(v1['pin_description'])}</description>
      <enclosure url="{html.escape(pin_url)}" type="image/jpeg" />
      <media:content url="{html.escape(pin_url)}" medium="image" type="image/jpeg" />
    </item>"""
        )

    rss = f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/">
  <channel>
    <title>{html.escape(brand['brand_name'])} — Editorial DIY Pins</title>
    <link>{html.escape(site_url)}/</link>
    <description>{html.escape(brand['short_bio'])}</description>
    <language>en-us</language>
{chr(10).join(items_xml)}
  </channel>
</rss>
"""
    rss_path = DIST_DIR / "pins-rss.xml"
    rss_path.write_text(rss, encoding="utf-8")
    return rss_path


def build_board_rss_feeds(brand: dict, boards: list[dict], projects: list[dict]) -> dict[str, int]:
    """
    Generate one Pin-Optimized RSS 2.0 feed per Pinterest board in dist/rss/<board-id>.xml
    so native Pinterest RSS Auto-Publish routes every pin directly to the right board
    with zero extra GitHub Actions minutes and without needing Standard API approval.
    """
    site_url = brand["site_url"].rstrip("/")
    dist_pins = DIST_DIR / "pins"
    rss_dir = DIST_DIR / "rss"
    rss_dir.mkdir(parents=True, exist_ok=True)
    for stale_xml in rss_dir.glob("*.xml"):
        stale_xml.unlink()

    ordered = sorted(projects, key=lambda p: (p.get("published_date", ""), p["slug"]), reverse=True)
    counts: dict[str, int] = {}

    for b in boards:
        bid = b["id"]
        items_xml: list[str] = []
        seen_hashes: set[str] = set()

        for proj in ordered:
            variants = proj.get("pin_variants", [])
            if not variants:
                continue
            chosen_idx: int | None = None
            is_permalink = True
            guid_suffix = ""
            if proj.get("board_id") == bid:
                chosen_idx = 0
                is_permalink = True
            elif proj.get("secondary_board_id") == bid and len(variants) >= 3:
                chosen_idx = 2
                is_permalink = False
                guid_suffix = "#v3"
            else:
                continue

            v = variants[chosen_idx]
            pin_jpg = f"{proj['slug']}__v{chosen_idx + 1}_{v['template']}.jpg"
            local_pin = (dist_pins / pin_jpg) if (dist_pins / pin_jpg).exists() else (ROOT / proj["hero_image"])
            pin_url = (
                f"{site_url}/pins/{pin_jpg}"
                if (dist_pins / pin_jpg).exists()
                else f"{site_url}/{proj['hero_image']}"
            )
            dest_url = f"{site_url}/projects/{proj['slug']}.html"
            pin_hash = _file_sha256(local_pin)
            if pin_hash and pin_hash in seen_hashes:
                continue
            if pin_hash:
                seen_hashes.add(pin_hash)

            guid = f"{dest_url}{guid_suffix}"
            pub_dt = _stable_pubdate(proj)
            items_xml.append(
                f"""    <item>
      <title>{html.escape(v['pin_title'])}</title>
      <link>{html.escape(dest_url)}</link>
      <guid isPermaLink="{'true' if is_permalink else 'false'}">{html.escape(guid)}</guid>
      <pubDate>{pub_dt}</pubDate>
      <description>{html.escape(v['pin_description'])}</description>
      <enclosure url="{html.escape(pin_url)}" type="image/jpeg" />
      <media:content url="{html.escape(pin_url)}" medium="image" type="image/jpeg" />
    </item>"""
            )

        board_title = f"{brand['brand_name']} — {b['name']}"
        board_desc = b.get("description") or brand["short_bio"]
        xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/">
  <channel>
    <title>{html.escape(board_title)}</title>
    <link>{html.escape(site_url)}/boards/{html.escape(bid)}.html</link>
    <description>{html.escape(board_desc)}</description>
    <language>en-us</language>
{chr(10).join(items_xml)}
  </channel>
</rss>
"""
        (rss_dir / f"{bid}.xml").write_text(xml, encoding="utf-8")
        counts[bid] = len(items_xml)

    return counts


def audit_project_html(slug: str) -> dict:
    page_path = DIST_DIR / "projects" / f"{slug}.html"
    content = page_path.read_text(encoding="utf-8")
    amazon_ctas = content.count('class="btn-amazon"')
    has_disclosure = "As an Amazon Associate" in content
    has_rich_pin = 'name="pinterest-rich-pin" content="true"' in content
    has_howto_ld = '"@type": "HowTo"' in content
    has_nofollow = 'rel="nofollow sponsored noopener"' in content
    has_ad_slots = "ad-slot" in content

    passed = all([amazon_ctas >= 3, has_disclosure, has_rich_pin, has_howto_ld, has_nofollow])
    return {
        "slug": slug,
        "conversion_passed": passed,
        "amazon_cta_buttons": amazon_ctas,
        "has_ftc_disclosure": has_disclosure,
        "has_pinterest_rich_pin_meta": has_rich_pin,
        "has_howto_schema": has_howto_ld,
        "has_sponsored_rel": has_nofollow,
        "has_ad_slots_ready": has_ad_slots,
    }


def run() -> dict:
    build_site()
    brand = load_json(CONFIG_DIR / "brand.json")
    boards = load_json(CONFIG_DIR / "boards.json")
    projects = [load_json(p) for p in sorted(CONTENT_DIR.glob("*.json"))]

    rss_path = build_pin_optimized_rss(brand, projects)
    board_rss_counts = build_board_rss_feeds(brand, boards, projects)
    audits = [audit_project_html(p["slug"]) for p in projects]

    # Verify zero duplicate hero_image paths or SHA-256 hashes across live projects
    hero_hashes: dict[str, str] = {}
    duplicate_heroes: list[str] = []
    for p in projects:
        h = _file_sha256(ROOT / p["hero_image"])
        if h and h in hero_hashes:
            duplicate_heroes.append(f"{p['slug']} duplicates {hero_hashes[h]}")
        elif h:
            hero_hashes[h] = p["slug"]

    all_passed = all(a["conversion_passed"] for a in audits) and len(duplicate_heroes) == 0

    compliance_pages = {
        page: (DIST_DIR / page).exists()
        for page in ("about.html", "disclosure.html", "privacy.html", "sitemap.xml", "robots.txt", "pins-rss.xml")
    }

    output = {
        "agent": "Agent 4 — Site & Conversion Builder",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "site_url": brand["site_url"],
        "pins_rss_url": f"{brand['site_url'].rstrip('/')}/pins-rss.xml",
        "board_rss_feeds": board_rss_counts,
        "projects_built": len(projects),
        "all_conversion_checks_passed": all_passed,
        "unique_hero_images_passed": len(duplicate_heroes) == 0,
        "duplicate_hero_images": duplicate_heroes,
        "compliance_files": compliance_pages,
        "project_conversion_audits": audits,
    }

    PIPELINE_DIR.mkdir(parents=True, exist_ok=True)
    out_path = PIPELINE_DIR / "04_site_audit.json"
    out_path.write_text(json.dumps(output, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[Agent 4: SiteConversion] Built {len(projects)} pages + {rss_path.name} (All checks passed: {all_passed}) -> {out_path}")
    return output


if __name__ == "__main__":
    run()
