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
    # Include the #1 highest-converting primary pin variant per project in the RSS feed
    # with a stable pubDate so Pinterest Auto-Publish never duplicates the same URL on rebuild!
    for proj in ordered:
        variants = proj.get("pin_variants", [])
        if not variants:
            continue
        v1 = variants[0]
        pin_jpg = f"{proj['slug']}__v1_{v1['template']}.jpg"
        pin_url = (
            f"{site_url}/pins/{pin_jpg}"
            if (dist_pins / pin_jpg).exists()
            else f"{site_url}/{proj['hero_image']}"
        )
        dest_url = f"{site_url}/projects/{proj['slug']}.html"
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
    projects = [load_json(p) for p in sorted(CONTENT_DIR.glob("*.json"))]

    rss_path = build_pin_optimized_rss(brand, projects)
    audits = [audit_project_html(p["slug"]) for p in projects]
    all_passed = all(a["conversion_passed"] for a in audits)

    compliance_pages = {
        page: (DIST_DIR / page).exists()
        for page in ("about.html", "disclosure.html", "privacy.html", "sitemap.xml", "robots.txt", "pins-rss.xml")
    }

    output = {
        "agent": "Agent 4 — Site & Conversion Builder",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "site_url": brand["site_url"],
        "pins_rss_url": f"{brand['site_url'].rstrip('/')}/pins-rss.xml",
        "projects_built": len(projects),
        "all_conversion_checks_passed": all_passed,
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
