"""
Build the complete Nook & Clever static website into dist/ (ready for 1-click Netlify deploy).
Includes:
- Editorial home page, 8 SEO Pinterest board hubs, all DIY project pages
- Pinterest Rich Pin Open Graph tags + Schema.org HowTo JSON-LD
- Amazon Associates affiliate URL resolution (direct SiteStripe URL or tagged search fallback)
- Required compliance pages (About, Affiliate Disclosure, Privacy Policy)
- sitemap.xml, robots.txt, rss.xml
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote_plus

from jinja2 import Environment, FileSystemLoader, select_autoescape

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
CONTENT_DIR = ROOT / "content" / "projects"
TEMPLATES_DIR = ROOT / "templates" / "site"
ASSETS_DIR = ROOT / "assets"
DIST_DIR = ROOT / "dist"


def load_json(path: Path):
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def load_direct_amazon_overrides() -> dict[str, str]:
    path = CONFIG_DIR / "amazon_links.json"
    if not path.exists():
        return {}
    raw = load_json(path)
    return {
        k.strip(): v.strip()
        for k, v in raw.items()
        if not k.startswith("_") and isinstance(v, str) and v.strip()
    }


def resolve_amazon_url(
    supply: dict,
    tag: str,
    direct_overrides: dict[str, str] | None = None,
) -> tuple[str, str, bool]:
    query_text = (supply.get("amazon_query") or supply.get("name", "")).strip()
    search_url = f"https://www.amazon.com/s?k={quote_plus(query_text)}&tag={tag}"

    direct = (supply.get("amazon_url") or "").strip()
    if not direct or "/s?" in direct or "/s/" in direct:
        direct = (direct_overrides or {}).get(query_text, "").strip()

    if direct and "/s?" not in direct and "/s/" not in direct:
        if "amazon.com" in direct and "tag=" not in direct:
            sep = "&" if "?" in direct else "?"
            direct = f"{direct}{sep}tag={tag}"
        return direct, search_url, True

    return search_url, search_url, False


def resolve_supply_icon(supply: dict, resolved_url: str = "") -> tuple[str, bool]:
    explicit = (supply.get("image") or "").strip()
    if explicit:
        return explicit, not explicit.lower().endswith(".svg")
    match = re.search(r"/dp/([A-Z0-9]{10})", resolved_url or "")
    if match:
        asin = match.group(1)
        rel_photo = f"assets/images/supplies/{asin}.jpg"
        if (ASSETS_DIR / "images" / "supplies" / f"{asin}.jpg").exists():
            return rel_photo, True
    name = (supply.get("name") or "").lower()
    rules = [
        ("cart", ("rolling", "cart")),
        ("magnetic", ("magnetic", "lint bin")),
        ("jar", ("jar", "dispenser")),
        ("pullout", ("l-shaped", "pull-out", "sliding under-sink")),
        ("turntable", ("turntable", "lazy susan")),
        ("mat", ("drip mat", "drip liner", "cabinet mat")),
        ("hooks", ("hook", "peg rail")),
        ("bench", ("bench", "shoe rack")),
        ("ledge", ("ledge", "floating")),
        ("tile", ("tile", "backsplash", "peel-and-stick")),
        ("led", ("led", "light bar")),
        ("pulls", ("pull", "knob", "half-moon")),
        ("tape", ("tape", "frogtape")),
        ("brush", ("brush", "bristle")),
        ("pillow", ("pillow", "cushion")),
        ("lamp", ("lamp", "lighting")),
        ("polewrap", ("pole wrap", "fluted", "tambour")),
        ("adhesive", ("adhesive", "loctite", "glue")),
        ("paint", ("paint", "polycrylic", "sealer", "stain")),
        ("compound", ("compound", "plaster")),
        ("trowel", ("trowel", "spreader")),
        ("canvas", ("canvas", "frame")),
        ("strips", ("hanging strips", "velcro", "command")),
        ("basket", ("basket", "hyacinth", "seagrass", "wire storage")),
    ]
    for icon_name, keywords in rules:
        if any(kw in name for kw in keywords):
            return f"assets/icons/supplies/{icon_name}.svg", False
    return "assets/icons/supplies/basket.svg", False


def parse_usd(value: str) -> int:
    m = re.search(r"\d+(?:\.\d+)?", str(value or ""))
    return int(round(float(m.group(0)))) if m else 0


def enrich_supply_tiers(proj: dict) -> None:
    supplies = proj.get("supplies", [])
    if proj.get("display_mode") == "roundup":
        proj["core_supplies"] = list(supplies)
        proj["optional_supplies"] = []
        proj["budget_breakdown"] = {
            "core_total": proj["specs"]["budget"],
            "full_total": f"${sum(parse_usd(s.get('price', '')) for s in supplies)}",
            "has_optional": False,
            "is_roundup": True,
        }
        return

    budget_val = parse_usd(proj.get("specs", {}).get("budget", ""))
    core: list[dict] = []
    optional: list[dict] = []
    running = 0

    for idx, item in enumerate(supplies):
        price_val = parse_usd(item.get("price", ""))
        explicit_tier = (item.get("tier") or "").strip().lower()
        if explicit_tier == "optional":
            optional.append(item)
        elif explicit_tier == "core":
            core.append(item)
            running += price_val
        else:
            if idx == 0 or (budget_val > 0 and running + price_val <= budget_val + 4):
                core.append(item)
                running += price_val
            else:
                optional.append(item)

    full_total = sum(parse_usd(s.get("price", "")) for s in supplies)
    core_total = sum(parse_usd(s.get("price", "")) for s in core)
    proj["core_supplies"] = core
    proj["optional_supplies"] = optional
    proj["budget_breakdown"] = {
        "core_total": f"${core_total}" if core_total else proj["specs"]["budget"],
        "full_total": f"${full_total}" if full_total else proj["specs"]["budget"],
        "has_optional": len(optional) > 0,
        "is_roundup": False,
    }


def build_howto_json_ld(project: dict, brand: dict, canonical_url: str, og_image: str) -> str:
    data = {
        "@context": "https://schema.org",
        "@type": "HowTo",
        "name": project["title"],
        "description": project["meta_description"],
        "image": og_image,
        "estimatedCost": {
            "@type": "MonetaryAmount",
            "currency": brand["market"]["currency"],
            "value": project["specs"]["budget"].replace("$", "").strip(),
        },
        "supply": [
            {"@type": "HowToSupply", "name": item["name"]}
            for item in project.get("supplies", [])
        ],
        "step": [
            {
                "@type": "HowToStep",
                "name": step["heading"],
                "text": step["body"],
            }
            for step in project.get("steps", [])
        ],
        "author": {
            "@type": "Person",
            "name": brand["founder_persona"]["name"],
        },
        "publisher": {
            "@type": "Organization",
            "name": brand["brand_name"],
            "url": brand["site_url"],
        },
        "mainEntityOfPage": canonical_url,
    }
    return json.dumps(data, indent=2, ensure_ascii=False)


def build_site() -> None:
    brand = load_json(CONFIG_DIR / "brand.json")
    boards = load_json(CONFIG_DIR / "boards.json")
    board_map = {b["id"]: b for b in boards}
    site_url = brand["site_url"].rstrip("/")
    amazon_tag = brand["monetization"]["amazon_associates_tag"]
    direct_overrides = load_direct_amazon_overrides()

    projects = []
    for pfile in sorted(CONTENT_DIR.glob("*.json")):
        proj = load_json(pfile)
        for item in proj.get("supplies", []):
            url, search_url, is_direct = resolve_amazon_url(item, amazon_tag, direct_overrides)
            item["resolved_url"] = url
            item["search_url"] = search_url
            item["is_direct_url"] = is_direct
            img_path, is_photo = resolve_supply_icon(item, url)
            item["image"] = img_path
            item["is_product_photo"] = is_photo
        proj["browse_more_url"] = (
            f"https://www.amazon.com/s?k={quote_plus(proj['short_title'] + ' renter organizer')}&tag={amazon_tag}"
        )
        enrich_supply_tiers(proj)
        projects.append(proj)

    projects.sort(key=lambda p: (p.get("published_date", ""), p["slug"]), reverse=True)

    board_counts: dict[str, int] = {b["id"]: 0 for b in boards}
    for proj in projects:
        if proj["board_id"] in board_counts:
            board_counts[proj["board_id"]] += 1
        sec = proj.get("secondary_board_id")
        if sec and sec in board_counts and sec != proj["board_id"]:
            board_counts[sec] += 1
    active_boards = [b for b in boards if board_counts.get(b["id"], 0) > 0]

    # Clean and prepare dist/
    if DIST_DIR.exists():
        shutil.rmtree(DIST_DIR)
    (DIST_DIR / "projects").mkdir(parents=True, exist_ok=True)
    (DIST_DIR / "boards").mkdir(parents=True, exist_ok=True)
    shutil.copytree(ASSETS_DIR, DIST_DIR / "assets")

    env = Environment(
        loader=FileSystemLoader(str(TEMPLATES_DIR)),
        autoescape=select_autoescape(["html", "xml"]),
    )
    css_bytes = (ASSETS_DIR / "css" / "style.css").read_bytes()
    env.globals["css_version"] = hashlib.md5(css_bytes).hexdigest()[:8]
    env.globals["active_boards"] = active_boards
    env.globals["board_counts"] = board_counts

    urls_for_sitemap: list[tuple[str, str]] = []
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    # 1. Home page
    home_tpl = env.get_template("index.html")
    featured = projects[0]
    home_html = home_tpl.render(
        brand=brand,
        boards=boards,
        board_map=board_map,
        projects=projects,
        featured=featured,
        active_nav="home",
        root_prefix="",
        page_title=f"{brand['brand_name']} — {brand['tagline']}",
        meta_description=brand["short_bio"],
        canonical_url=f"{site_url}/",
        og_type="website",
        og_image=f"{site_url}/{featured['hero_image']}",
    )
    (DIST_DIR / "index.html").write_text(home_html, encoding="utf-8")
    urls_for_sitemap.append((f"{site_url}/", today))

    # 2. Individual Project pages
    proj_tpl = env.get_template("project.html")
    for proj in projects:
        board = board_map[proj["board_id"]]
        canonical = f"{site_url}/projects/{proj['slug']}.html"
        og_img = f"{site_url}/{proj['hero_image']}"
        related = [p for p in projects if p["slug"] != proj["slug"]][:4]
        howto_ld = build_howto_json_ld(proj, brand, canonical, og_img)
        html = proj_tpl.render(
            brand=brand,
            boards=boards,
            board=board,
            board_map=board_map,
            project=proj,
            related_projects=related,
            howto_json_ld=howto_ld,
            active_nav=board["slug"],
            root_prefix="../",
            page_title=f"{proj['title']} | {brand['brand_name']}",
            meta_description=proj["meta_description"],
            canonical_url=canonical,
            og_type="article",
            og_image=og_img,
        )
        (DIST_DIR / "projects" / f"{proj['slug']}.html").write_text(html, encoding="utf-8")
        urls_for_sitemap.append((canonical, proj.get("updated_date", today)))

    # 3. Board / Category hub pages
    cat_tpl = env.get_template("category.html")
    for b in boards:
        b_projects = [
            p for p in projects
            if p["board_id"] == b["id"] or p.get("secondary_board_id") == b["id"]
        ]
        canonical = f"{site_url}/boards/{b['slug']}.html"
        og_img = (
            f"{site_url}/{b_projects[0]['hero_image']}"
            if b_projects
            else f"{site_url}/assets/brand/pinterest-banner.jpg"
        )
        html = cat_tpl.render(
            brand=brand,
            boards=boards,
            board=b,
            board_map=board_map,
            board_projects=b_projects,
            fallback_boards=active_boards[:3],
            active_nav=b["slug"],
            root_prefix="../",
            page_title=f"{b['name']} | {brand['brand_name']}",
            meta_description=b["description"],
            canonical_url=canonical,
            og_type="website",
            og_image=og_img,
        )
        (DIST_DIR / "boards" / f"{b['slug']}.html").write_text(html, encoding="utf-8")
        urls_for_sitemap.append((canonical, today))

    # 4. Compliance & E-E-A-T pages (About, Affiliate Disclosure, Privacy Policy)
    starter_links = "".join(
        f'<li><a class="text-link" href="projects/{p["slug"]}.html">{p["short_title"]}</a> ({p["specs"]["budget"]} &bull; {p["specs"]["time"]})</li>'
        for p in projects[:3]
    )
    legal_tpl = env.get_template("legal.html")
    legal_pages = [
        (
            "about.html",
            "About Us",
            f"About {brand['brand_name']}",
            f"Meet {brand['founder_persona']['name']} and see how {brand['brand_name']} tests renter-safe small-space DIY projects under $50.",
            f"""
            <div class="author-card" id="clara">
              <img class="author-avatar" src="assets/brand/clara-bennett.jpg" alt="{brand['founder_persona']['name']}" />
              <div>
                <h2>{brand['founder_persona']['name']}</h2>
                <p class="author-role">{brand['founder_persona']['role']}</p>
                <p>{brand['founder_persona']['bio']}</p>
              </div>
            </div>
            <h2>How Every Guide Is Vetted</h2>
            <ul>
              <li><strong>Real measurements first:</strong> We call out narrow 5.5-inch washer gaps, P-trap pipe clearance, and standard US cabinet hardware spacing before you spend a dollar.</li>
              <li><strong>Security-deposit respect:</strong> Every wall, tile, and hardware hack includes clear move-out removal notes.</li>
              <li><strong>Honest trade-offs:</strong> Every article calls out common mistakes to avoid before buying so you do not order organizers that jam or fail in real apartments.</li>
            </ul>
            <h2>Popular Starter Guides</h2>
            <ul>
              {starter_links}
            </ul>
            <p>Questions or collaboration inquiries? Reach out at <a class="text-link" href="mailto:{brand['contact_email']}">{brand['contact_email']}</a>.</p>
            """,
        ),
        (
            "disclosure.html",
            "FTC & Amazon Compliance",
            "Affiliate Disclosure",
            f"How {brand['brand_name']} earns Amazon Associates affiliate commissions and keeps DIY tutorials free.",
            f"""
            <p><strong>{brand['brand_name']}</strong> is a participant in the Amazon Services LLC Associates Program, an affiliate advertising program designed to provide a means for sites to earn advertising fees by advertising and linking to Amazon.com.</p>
            <p>When you click on product recommendations or supply lists in our tutorials and make a qualifying purchase, we may earn a small commission at <strong>zero extra cost to you</strong>. This helps keep our step-by-step guides and printable checklists completely free.</p>
            <p>We only recommend supplies, tools, and organizers that fit the specific measurements and budget goals of each project.</p>
            """,
        ),
        (
            "privacy.html",
            "Legal",
            "Privacy Policy",
            f"Privacy, cookie, analytics, and affiliate referral policy for {brand['brand_name']}.",
            f"""
            <p><strong>Last updated:</strong> {today}</p>
            <p>{brand['brand_name']} respects your privacy. This website is a static editorial publication hosted via Netlify.</p>
            <h2>Cookies, Analytics &amp; Advertising</h2>
            <p>We may use privacy-friendly analytics, Pinterest tags, and third-party advertising networks (such as Google AdSense or Mediavine) that place cookies to serve relevant ads and measure traffic performance.</p>
            <h2>Affiliate Links</h2>
            <p>Clicking outbound links to retailers such as Amazon.com may set a standard 24-hour affiliate referral cookie governed by that retailer's privacy policy.</p>
            <h2>Contact</h2>
            <p>For privacy requests, contact <a class="text-link" href="mailto:{brand['contact_email']}">{brand['contact_email']}</a>.</p>
            """,
        ),
    ]
    for filename, eyebrow, heading, page_desc, body_html in legal_pages:
        canonical = f"{site_url}/{filename}"
        html = legal_tpl.render(
            brand=brand,
            boards=boards,
            active_nav=filename.replace(".html", ""),
            root_prefix="",
            eyebrow=eyebrow,
            heading=heading,
            body_html=body_html,
            page_title=f"{heading} | {brand['brand_name']}",
            meta_description=page_desc,
            canonical_url=canonical,
            og_type="website",
            og_image=f"{site_url}/assets/brand/pinterest-banner.jpg",
        )
        (DIST_DIR / filename).write_text(html, encoding="utf-8")
        urls_for_sitemap.append((canonical, today))

    # 4b. Branded 404.html for Netlify
    not_found_html = legal_tpl.render(
        brand=brand,
        boards=boards,
        active_nav="",
        root_prefix="/",
        eyebrow="404",
        heading="Page Not Found",
        body_html=f"""
        <p>We could not find that guide or page. It may have moved, or the URL may have a typo.</p>
        <h2>Popular Under-$50 Guides</h2>
        <ul>
          {starter_links.replace('href="projects/', 'href="/projects/')}
        </ul>
        <div class="btn-row" style="margin-top:24px;">
          <a class="btn btn-primary" href="/index.html">Explore All {len(projects)} Guides &rarr;</a>
        </div>
        """,
        page_title=f"Page Not Found | {brand['brand_name']}",
        meta_description=f"Page not found on {brand['brand_name']}. Browse our small-space DIY and renter makeover guides.",
        canonical_url=f"{site_url}/404.html",
        og_type="website",
        og_image=f"{site_url}/assets/brand/pinterest-banner.jpg",
    )
    (DIST_DIR / "404.html").write_text(not_found_html, encoding="utf-8")

    # 5. sitemap.xml
    sitemap_entries = "\n".join(
        f"  <url><loc>{loc}</loc><lastmod>{lastmod}</lastmod></url>"
        for loc, lastmod in urls_for_sitemap
    )
    sitemap_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f"{sitemap_entries}\n"
        "</urlset>\n"
    )
    (DIST_DIR / "sitemap.xml").write_text(sitemap_xml, encoding="utf-8")

    # 6. robots.txt
    robots_txt = f"User-agent: *\nAllow: /\n\nSitemap: {site_url}/sitemap.xml\n"
    (DIST_DIR / "robots.txt").write_text(robots_txt, encoding="utf-8")

    # 7. rss.xml (useful for Pinterest RSS Auto-Publishing or IFTTT/Zapier if ever desired!)
    rss_items = []
    for p in projects:
        link = f"{site_url}/projects/{p['slug']}.html"
        img = f"{site_url}/{p['hero_image']}"
        rss_items.append(
            f"""    <item>
      <title>{p['title'].replace('&', '&amp;')}</title>
      <link>{link}</link>
      <guid>{link}</guid>
      <description>{p['meta_description'].replace('&', '&amp;')}</description>
      <enclosure url="{img}" type="image/jpeg" />
    </item>"""
        )
    rss_xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>{brand['brand_name'].replace('&', '&amp;')}</title>
    <link>{site_url}/</link>
    <description>{brand['short_bio'].replace('&', '&amp;')}</description>
{chr(10).join(rss_items)}
  </channel>
</rss>
"""
    (DIST_DIR / "rss.xml").write_text(rss_xml, encoding="utf-8")

    print(f"[build_site] Built {len(projects)} project guides, {len(boards)} board hubs, and 3 policy pages into {DIST_DIR}")


if __name__ == "__main__":
    build_site()
