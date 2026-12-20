"""
AGENT 1 — Trend & Viral Niche Scout (Nook & Clever Crew)
Hunts BOTH:
  A) Live rising US trends right now (editorial home/DIY RSS + Google News + 45-60 day Pinterest seasonal wave)
  B) High-converting EVERGREEN formats proven in the US small-space DIY & organization niche
Scores every candidate (0-100) by Trend Velocity + Evergreen Demand + Amazon Buyer Intent + Anti-Duplicate Novelty,
and writes structured handoff -> data/pipeline/01_trend_queue.json (+ docs/WEEKLY_BRIEF.md).
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote_plus

import feedparser
import requests

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
CONTENT_DIR = ROOT / "content" / "projects"
PIPELINE_DIR = ROOT / "data" / "pipeline"
DOCS_DIR = ROOT / "docs"

USER_AGENT = "Mozilla/5.0 (compatible; NookAndCleverCrew/2.0; +https://nookandclever.lucasspierferrari.workers.dev)"

# Reliable live US editorial & trend feeds
LIVE_FEEDS = [
    ("Apartment Therapy", "https://www.apartmenttherapy.com/main.rss"),
    ("Young House Love (DIY)", "https://www.younghouselove.com/feed/"),
    ("A Beautiful Mess (DIY)", "https://abeautifulmess.com/feed"),
    ("Google News: Small Space Organization", "https://news.google.com/rss/search?q=small+space+organization+renter+friendly+budget+amazon&hl=en-US&gl=US&ceid=US:en"),
    ("Google News: Viral Renter & Small-Space Hacks (7d)", "https://news.google.com/rss/search?q=(%22renter+friendly%22+OR+%22small+space%22+OR+%22amazon+home+finds%22+OR+%22ikea+hack%22)+when:7d&hl=en-US&gl=US&ceid=US:en"),
    ("Google News: Trending Home Organization (7d)", "https://news.google.com/rss/search?q=(%22home+organization%22+OR+%22pantry+organization%22+OR+%22closet+organization%22+OR+%22under+sink%22)+when:7d&hl=en-US&gl=US&ceid=US:en"),
]

OFF_TOPIC_TERMS = ("congress", "digital signage", "band", "album", "concert", "tour dates", "election", "stock market")

# Proven EVERGREEN high-CTR, high-Amazon-conversion Pinterest DIY clusters in our exact niche
EVERGREEN_NICHE_WINNERS = [
    {
        "title": "Over-the-Toilet Small Bathroom Storage Ideas That Don't Look Cluttered",
        "board_id": "renter-kitchen-bath",
        "evergreen_score": 91,
        "why_it_wins": "Massive year-round US search volume; high conversion on bamboo shelves, woven baskets, and brass toilet-paper stands.",
        "amazon_seed": "over the toilet storage shelf narrow bamboo renter friendly",
        "budget_target": "$36",
    },
    {
        "title": "Tiny Reach-In Closet Double-Space Hacks Using Velvet Hangers & Tiered Rods",
        "board_id": "entryway-closet-hacks",
        "evergreen_score": 90,
        "why_it_wins": "Top Q1 + year-round search term; huge multi-item Amazon cart value (rod extenders, slim hangers, shelf dividers).",
        "amazon_seed": "closet rod extender double hanging space shelf dividers acrylic",
        "budget_target": "$32",
    },
    {
        "title": "Rental Pantry Organization With Clear Turntables & Under-Shelf Baskets",
        "board_id": "under-30-amazon-finds",
        "evergreen_score": 93,
        "why_it_wins": "One of the highest-converting Amazon Associates categories on Pinterest; visual before/after triggers massive outbound clicks.",
        "amazon_seed": "clear lazy susan pantry turntable under shelf wire basket",
        "budget_target": "$29",
    },
    {
        "title": "Peel-and-Stick Contact Paper Countertop Makeover (Warm Butcher Block Look)",
        "board_id": "renter-kitchen-bath",
        "evergreen_score": 89,
        "why_it_wins": "Viral renter transformation format; readers click straight through for the exact thick waterproof vinyl brand & smoothing tool.",
        "amazon_seed": "thick waterproof butcher block contact paper countertop renter",
        "budget_target": "$28",
    },
    {
        "title": "Thrift Store Lamp Makeover Using Baking Soda Paint for a Ceramic Stone Look",
        "board_id": "ikea-thrift-flips",
        "evergreen_score": 87,
        "why_it_wins": "High save-to-click ratio in DIY crafts & Neo-Deco; low supply cost ($16) with dramatic visual contrast.",
        "amazon_seed": "linen drum lamp shade warm matte chalk paint baking soda diy",
        "budget_target": "$24",
    },
    {
        "title": "No-Drill Cord Hiding & Aesthetic Desk Nook Setup for Tiny Apartments",
        "board_id": "weekend-micro-makeovers",
        "evergreen_score": 88,
        "why_it_wins": "Remote-work small-space staple; converts cleanly on adhesive cable raceways, under-desk trays, and warm monitor light bars.",
        "amazon_seed": "paintable adhesive cord hider under desk cable management tray",
        "budget_target": "$34",
    },
    {
        "title": "DIY Scalloped Shelf Trim & Painted Bookshelf Backing Micro-Makeover",
        "board_id": "weekend-micro-makeovers",
        "evergreen_score": 86,
        "why_it_wins": "Taps directly into the 2026 FunHaus/whimsical micro-makeover wave with an achievable 90-minute weekend scope.",
        "amazon_seed": "wood scalloped trim molding unfinished diy peel and stick wallpaper",
        "budget_target": "$31",
    },
    {
        "title": "5-Ingredient Natural DIY Cleaning Sprays & Amber Glass Refill Station",
        "board_id": "seasonal-home-resets",
        "evergreen_score": 88,
        "why_it_wins": "Massive seasonal spike every January & Spring; converts strongly on amber spray bottles, microfiber cloths, and caddy baskets.",
        "amazon_seed": "amber glass spray bottles 16 oz labels cleaning caddy organizer",
        "budget_target": "$27",
    },
]

SEASONAL_LEAD_MAP = {
    1: ("Spring Declutter & Pantry Reset", ["seasonal-home-resets", "entryway-closet-hacks", "under-30-amazon-finds"]),
    2: ("Spring Refresh & Small Balcony Nooks", ["seasonal-home-resets", "renter-kitchen-bath", "weekend-micro-makeovers"]),
    3: ("Spring Micro-Makeovers & Thrift Flips", ["weekend-micro-makeovers", "ikea-thrift-flips", "budget-wall-art-decor"]),
    4: ("Light Summer Refresh & Coffee Bar DIY", ["renter-kitchen-bath", "under-30-amazon-finds", "budget-wall-art-decor"]),
    5: ("First Apartment & Moving-In Renter Hacks", ["renter-kitchen-bath", "entryway-closet-hacks", "small-laundry-organization"]),
    6: ("Studio Zoning & Back-to-Campus Storage", ["under-30-amazon-finds", "entryway-closet-hacks", "small-laundry-organization"]),
    7: ("Back-to-Routine Entryway & Mudroom Prep", ["entryway-closet-hacks", "weekend-micro-makeovers", "small-laundry-organization"]),
    8: ("Cozy Fall Apartment Upgrades Under $40", ["weekend-micro-makeovers", "budget-wall-art-decor", "seasonal-home-resets"]),
    9: ("Guest Bath & Holiday Hosting Prep", ["seasonal-home-resets", "renter-kitchen-bath", "under-30-amazon-finds"]),
    10: ("Small-Space Holiday Hosting & Storage", ["seasonal-home-resets", "entryway-closet-hacks", "budget-wall-art-decor"]),
    11: ("New Year Organization Wave (Peak Q1 Search)", ["small-laundry-organization", "under-30-amazon-finds", "seasonal-home-resets"]),
    12: ("January Home Reset & Cozy Winter Micro-Makeovers", ["small-laundry-organization", "entryway-closet-hacks", "under-30-amazon-finds", "seasonal-home-resets"]),
}

BUYER_TERMS = [
    "amazon", "organizer", "storage", "cart", "shelf", "shelves", "basket", "peel and stick",
    "contact paper", "hardware", "pulls", "hooks", "led", "lamp", "paint", "limewash",
    "ikea", "thrift", "flip", "under $", "budget", "renter", "apartment", "small space",
    "tiny", "closet", "laundry", "pantry", "under sink", "entryway", "bathroom", "kitchen",
    "backsplash", "plaster", "fluted", "diy", "turntable", "bin", "rack", "cabinet",
]

TREND_2026_TERMS = [
    "laundry", "utility", "cool blue", "limewash", "neo-deco", "fluted", "micro-makeover",
    "renter", "no-drill", "peel and stick", "upcycle", "thrift", "plaster", "scalloped",
    "striped", "reading nook", "drop zone", "rattan", "curated", "reset", "pantry",
]


def load_json(path: Path):
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def tokenize(text: str) -> set[str]:
    stop = {"the", "and", "for", "with", "your", "that", "this", "from", "into", "how", "under", "diy", "ideas", "hacks", "room", "home", "small"}
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 2 and w not in stop}


def map_board(text: str, boards: list[dict]) -> dict:
    low = text.lower()
    generic = {"room", "home", "small", "ideas", "hacks", "budget", "diy", "decor", "makeover", "friendly", "under", "finds", "storage", "organization"}
    best = boards[0]
    best_hits = -1
    for b in boards:
        hits = 0
        for kw in b["primary_keywords"]:
            if kw.lower() in low:
                hits += 4
            for w in re.findall(r"[a-z0-9]+", kw.lower()):
                if len(w) > 3 and w not in generic and re.search(rf"\b{re.escape(w)}\b", low):
                    hits += 2
        for w in re.findall(r"[a-z0-9]+", b["name"].lower()):
            if len(w) > 3 and w not in generic and re.search(rf"\b{re.escape(w)}\b", low):
                hits += 2
        if hits > best_hits:
            best_hits = hits
            best = b
    return best


def calc_novelty_overlap(title: str, existing_sets: list[set[str]]) -> float:
    toks = tokenize(title)
    if not toks:
        return 0.0
    return max(
        (len(toks & ex) / max(1, min(len(toks), len(ex))) for ex in existing_sets if ex),
        default=0.0,
    )


def run() -> dict:
    boards = load_json(CONFIG_DIR / "boards.json")
    board_map = {b["id"]: b for b in boards}
    published = [load_json(p) for p in CONTENT_DIR.glob("*.json")]
    existing_sets = [tokenize(f"{p['title']} {p['slug']}") for p in published]

    # Count current guides per board to boost under-served boards
    board_counts = {b["id"]: 0 for b in boards}
    for p in published:
        if p["board_id"] in board_counts:
            board_counts[p["board_id"]] += 1

    now = datetime.now(timezone.utc)
    lead_date = now + timedelta(days=50)
    season_label, season_boost_boards = SEASONAL_LEAD_MAP[now.month]

    # 1. Scan LIVE trending signals
    live_candidates = []
    feeds_ok = 0
    for name, url in LIVE_FEEDS:
        try:
            r = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=12)
            r.raise_for_status()
            parsed = feedparser.parse(r.text)
            if parsed.entries:
                feeds_ok += 1
            for entry in parsed.entries[:16]:
                title = (entry.get("title") or "").strip()
                link = (entry.get("link") or "").strip()
                summary = re.sub(r"<[^>]+>", " ", entry.get("summary") or "").strip()[:240]
                if not title:
                    continue
                blob = f"{title} {summary}".lower()
                if any(bad in blob for bad in OFF_TOPIC_TERMS):
                    continue
                board = map_board(blob, boards)
                buyer_hits = sum(1 for k in BUYER_TERMS if k in blob)
                trend_hits = sum(1 for k in TREND_2026_TERMS if k in blob)
                if buyer_hits == 0 and trend_hits == 0:
                    continue
                overlap = calc_novelty_overlap(title, existing_sets)
                seasonal_pts = 14 if board["id"] in season_boost_boards else 0
                gap_pts = 10 if board_counts.get(board["id"], 0) == 0 else 0
                dup_penalty = 35 if overlap >= 0.5 else 0
                score = min(100, max(10, 26 + buyer_hits * 7 + trend_hits * 8 + seasonal_pts + gap_pts - dup_penalty))
                live_candidates.append(
                    {
                        "signal_type": "live_trend",
                        "score": score,
                        "source": name,
                        "raw_title": title,
                        "summary": summary,
                        "source_url": link,
                        "board_id": board["id"],
                        "board_name": board["name"],
                        "buyer_intent_hits": buyer_hits,
                        "trend_hits": trend_hits,
                        "seasonal_match": board["id"] in season_boost_boards,
                        "is_duplicate_risk": overlap >= 0.5,
                    }
                )
        except Exception as exc:
            print(f"[Agent 1: TrendScout] Feed skipped '{name}': {exc}")

    # Deduplicate live titles
    seen = set()
    clean_live = []
    for item in sorted(live_candidates, key=lambda x: x["score"], reverse=True):
        key = re.sub(r"[^a-z0-9]", "", item["raw_title"].lower())[:38]
        if key in seen or item["is_duplicate_risk"]:
            continue
        seen.add(key)
        clean_live.append(item)

    # 2. Score EVERGREEN proven niche winners (filtered against already-published guides)
    evergreen_ranked = []
    for ev in EVERGREEN_NICHE_WINNERS:
        overlap = calc_novelty_overlap(ev["title"], existing_sets)
        if overlap >= 0.55:
            continue
        board = board_map[ev["board_id"]]
        seasonal_pts = 6 if ev["board_id"] in season_boost_boards else 0
        gap_pts = 8 if board_counts.get(ev["board_id"], 0) == 0 else 0
        final_score = min(100, ev["evergreen_score"] + seasonal_pts + gap_pts - 4)
        evergreen_ranked.append(
            {
                "signal_type": "evergreen_niche_winner",
                "score": final_score,
                "source": "Niche Evergreen Proven Bank (US Pinterest)",
                "raw_title": ev["title"],
                "summary": ev["why_it_wins"],
                "source_url": f"https://www.amazon.com/s?k={quote_plus(ev['amazon_seed'])}",
                "board_id": ev["board_id"],
                "board_name": board["name"],
                "budget_target": ev["budget_target"],
                "amazon_seed": ev["amazon_seed"],
                "seasonal_match": ev["board_id"] in season_boost_boards,
                "is_duplicate_risk": False,
            }
        )
    evergreen_ranked.sort(key=lambda x: x["score"], reverse=True)

    # 3. Blend top 50% Live Rising + 50% Evergreen Winners for balanced weekly growth
    blended_top = []
    for i in range(4):
        if i < len(evergreen_ranked):
            blended_top.append(evergreen_ranked[i])
        if i < len(clean_live):
            blended_top.append(clean_live[i])

    output = {
        "agent": "Agent 1 — Trend & Viral Niche Scout",
        "generated_at_utc": now.isoformat(),
        "seasonal_lead_window": f"{season_label} (publish now -> peaks ~{lead_date.strftime('%B %Y')})",
        "live_feeds_succeeded": feeds_ok,
        "total_live_signals": len(live_candidates),
        "board_coverage": board_counts,
        "blended_priority_queue": blended_top[:8],
        "top_live_trends": clean_live[:10],
        "top_evergreen_winners": evergreen_ranked[:8],
    }

    PIPELINE_DIR.mkdir(parents=True, exist_ok=True)
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    out_path = PIPELINE_DIR / "01_trend_queue.json"
    out_path.write_text(json.dumps(output, indent=2, ensure_ascii=False), encoding="utf-8")

    # Also refresh docs/WEEKLY_BRIEF.md
    md = [
        "# Nook & Clever — Weekly Trend + Evergreen Intelligence Brief",
        "",
        f"- **Generated:** {now.strftime('%Y-%m-%d %H:%M UTC')}",
        f"- **Seasonal Lead Window (45–60d ahead):** {output['seasonal_lead_window']}",
        f"- **Live Signals Scanned:** {len(live_candidates)} across {feeds_ok} active US feeds",
        f"- **Board Gaps (0 guides yet):** {', '.join(board_map[b]['short_label'] for b, c in board_counts.items() if c == 0) or 'None — all boards active!'}",
        "",
        "## Blended Priority Queue (Live Trends + Proven Evergreen Winners)",
        "",
    ]
    for idx, item in enumerate(output["blended_priority_queue"], 1):
        badge = "LIVE TREND" if item["signal_type"] == "live_trend" else "EVERGREEN WINNER"
        md.append(f"### {idx}. [{badge} • {item['score']}/100] {item['raw_title']}")
        md.append(f"- **Board:** {item['board_name']}")
        md.append(f"- **Source:** {item['source']}")
        md.append(f"- **Why / Signal:** {item['summary']}")
        md.append("")

    (DOCS_DIR / "WEEKLY_BRIEF.md").write_text("\n".join(md), encoding="utf-8")
    print(f"[Agent 1: TrendScout] Scanned {len(live_candidates)} live + {len(evergreen_ranked)} evergreen winners -> {out_path}")
    return output


if __name__ == "__main__":
    run()
