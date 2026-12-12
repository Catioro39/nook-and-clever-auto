"""
Nook & Clever — Live Pinterest & Home DIY Trend Scout Agent
Collects live US home/DIY/organization trend signals from public feeds (Reddit top weekly,
editorial interior/DIY RSS, and Google News trend queries), combines them with Pinterest's
45-60 day seasonal lead-time calendar, scores each opportunity for Amazon affiliate conversion
and renter-friendly fit, deduplicates against published guides, and exports:
  - data/weekly_trend_brief.json
  - docs/WEEKLY_BRIEF.md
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
DATA_DIR = ROOT / "data"
DOCS_DIR = ROOT / "docs"

USER_AGENT = "NookAndCleverTrendScout/1.0 (+https://nookandclever.com)"

# Pinterest requires publishing 45-60 days ahead of peak search waves.
SEASONAL_WINDOWS = {
    1: {
        "season_name": "Late Winter & Early Spring Refresh",
        "hot_themes": ["spring declutter checklist", "pantry organization reset", "entryway mudroom hacks", "linen closet makeover"],
        "board_boost": ["small-laundry-organization", "entryway-closet-hacks", "seasonal-home-resets"],
    },
    2: {
        "season_name": "Spring Refresh & Small Balcony / Patio Prep",
        "hot_themes": ["small apartment balcony DIY", "spring cleaning natural sprays", "bright kitchen peel and stick", "closet capsule organization"],
        "board_boost": ["seasonal-home-resets", "renter-kitchen-bath", "weekend-micro-makeovers"],
    },
    3: {
        "season_name": "Spring Micro-Makeovers & Outdoor Nooks",
        "hot_themes": ["renter balcony privacy screen", "pastel cool blue accent wall", "thrift store planter flip", "under sink spring reset"],
        "board_boost": ["weekend-micro-makeovers", "ikea-thrift-flips", "under-30-amazon-finds"],
    },
    4: {
        "season_name": "Early Summer Hosting & Light Refresh",
        "hot_themes": ["small dining nook makeover", "iced coffee bar station DIY", "bathroom spa refresh under 30", "woven natural fiber wall art"],
        "board_boost": ["renter-kitchen-bath", "budget-wall-art-decor", "under-30-amazon-finds"],
    },
    5: {
        "season_name": "Summer Apartment Cooling & Moving Season",
        "hot_themes": ["first apartment renter upgrades", "no-drill curtain hacks", "small bedroom storage under bed", "budget dorm and studio DIY"],
        "board_boost": ["renter-kitchen-bath", "entryway-closet-hacks", "under-30-amazon-finds"],
    },
    6: {
        "season_name": "Back-to-Campus & August Moving Wave",
        "hot_themes": ["tiny studio apartment zoning", "desk nook organization under 30", "peel and stick dorm upgrades", "rolling utility cart hacks"],
        "board_boost": ["under-30-amazon-finds", "small-laundry-organization", "entryway-closet-hacks"],
    },
    7: {
        "season_name": "Early Fall Cozy & Back-to-Routine Reset",
        "hot_themes": ["entryway drop zone back to school", "warm moody reading nook DIY", "pantry snack station organization", "thrift brass lamp flip"],
        "board_boost": ["entryway-closet-hacks", "weekend-micro-makeovers", "ikea-thrift-flips"],
    },
    8: {
        "season_name": "Fall Decor & Cozy Micro-Makeovers",
        "hot_themes": ["cozy fall apartment upgrades under 40", "textured plaster wall art warm tones", "mudroom boot tray DIY", "warm 2700k lighting hacks"],
        "board_boost": ["budget-wall-art-decor", "weekend-micro-makeovers", "seasonal-home-resets"],
    },
    9: {
        "season_name": "Holiday Hosting Prep & Guest Room Hacks",
        "hot_themes": ["tiny guest bathroom upgrade", "kitchen pantry holiday prep", "folding dining storage hacks", "candlelight entryway styling"],
        "board_boost": ["seasonal-home-resets", "renter-kitchen-bath", "under-30-amazon-finds"],
    },
    10: {
        "season_name": "Holiday Small-Space Decorating & Giftable DIY",
        "hot_themes": ["small apartment holiday decor storage", "budget handmade ornaments & frames", "entryway winter coat storage", "cozy hosting bar cart DIY"],
        "board_boost": ["seasonal-home-resets", "budget-wall-art-decor", "entryway-closet-hacks"],
    },
    11: {
        "season_name": "New Year Organization Reset (Biggest Q1 Pinterest Wave)",
        "hot_themes": ["new year home organization reset", "small laundry room makeover", "under sink pull out organizers", "declutter bathroom vanity under 30"],
        "board_boost": ["small-laundry-organization", "under-30-amazon-finds", "seasonal-home-resets"],
    },
    12: {
        "season_name": "January Organization Surge & Cozy Winter Micro-Makeovers",
        "hot_themes": ["january home reset checklist", "small closet organization hacks", "cool blue reading nook limewash", "IKEA fluted cabinet winter project"],
        "board_boost": ["small-laundry-organization", "entryway-closet-hacks", "weekend-micro-makeovers", "under-30-amazon-finds"],
    },
}

BUYER_INTENT_KEYWORDS = [
    "amazon", "organizer", "storage", "cart", "shelf", "shelves", "basket", "peel and stick",
    "contact paper", "hardware", "pulls", "hooks", "led", "lamp", "paint", "limewash",
    "ikea", "thrift", "flip", "under $", "budget", "cheap", "affordable", "renter",
    "apartment", "small space", "tiny", "closet", "laundry", "pantry", "under sink",
    "entryway", "mudroom", "bathroom", "kitchen", "backsplash", "plaster", "fluted", "diy",
]

BREAKOUT_2026_TERMS = [
    "laundry", "utility", "cool blue", "limewash", "neo-deco", "fluted", "micro-makeover",
    "renter", "no-drill", "peel and stick", "upcycle", "thrift flip", "plaster", "scalloped",
    "striped", "reading nook", "drop zone", "afrohemian", "rattan", "curated",
]

EDITORIAL_RSS_FEEDS = [
    ("Apartment Therapy", "https://www.apartmenttherapy.com/main.rss"),
    ("Google News: Pinterest DIY Trends", "https://news.google.com/rss/search?q=pinterest+DIY+home+organization+trends+renter+friendly&hl=en-US&gl=US&ceid=US:en"),
    ("Google News: Small Space Makeovers", "https://news.google.com/rss/search?q=small+space+organization+makeover+budget+amazon+finds&hl=en-US&gl=US&ceid=US:en"),
]

REDDIT_SUBS = [
    "organization",
    "DesignMyRoom",
    "DIY",
    "CleaningTips",
]


def load_json(path: Path):
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def normalize_tokens(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    stop = {"the", "and", "for", "with", "your", "that", "this", "from", "into", "how", "under", "diy", "ideas", "hacks"}
    return {w for w in words if len(w) > 2 and w not in stop}


def fetch_editorial_rss() -> list[dict]:
    items = []
    for source_name, url in EDITORIAL_RSS_FEEDS:
        try:
            resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=12)
            resp.raise_for_status()
            feed = feedparser.parse(resp.text)
            for entry in feed.entries[:18]:
                title = (entry.get("title") or "").strip()
                link = (entry.get("link") or "").strip()
                summary = re.sub(r"<[^>]+>", " ", entry.get("summary") or "").strip()[:260]
                if title:
                    items.append(
                        {
                            "source": source_name,
                            "title": title,
                            "summary": summary,
                            "url": link,
                            "engagement_hint": 12,
                        }
                    )
        except Exception as exc:
            print(f"[trend_scout] Warning: RSS source '{source_name}' skipped ({exc})")
    return items


def fetch_reddit_signals() -> list[dict]:
    items = []
    for sub in REDDIT_SUBS:
        url = f"https://www.reddit.com/r/{sub}/top.json?t=week&limit=15"
        try:
            resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=10)
            if resp.status_code != 200:
                print(f"[trend_scout] Info: Reddit r/{sub} returned HTTP {resp.status_code}, continuing.")
                continue
            data = resp.json()
            for child in data.get("data", {}).get("children", []):
                post = child.get("data", {})
                title = (post.get("title") or "").strip()
                score = int(post.get("score") or 0)
                if title and score >= 40:
                    items.append(
                        {
                            "source": f"Reddit r/{sub}",
                            "title": title,
                            "summary": (post.get("selftext") or "")[:220].replace("\n", " ").strip(),
                            "url": f"https://www.reddit.com{post.get('permalink', '')}",
                            "engagement_hint": min(30, score // 100 + 8),
                        }
                    )
        except Exception as exc:
            print(f"[trend_scout] Info: Reddit r/{sub} skipped ({exc})")
    return items


def map_to_best_board(text: str, boards: list[dict]) -> dict:
    low = text.lower()
    generic = {"room", "home", "small", "ideas", "hacks", "budget", "diy", "decor", "makeover", "friendly", "under", "finds", "storage", "organization"}
    best_board = boards[0]
    best_hits = -1
    for b in boards:
        hits = 0
        for kw in b["primary_keywords"]:
            if kw.lower() in low:
                hits += 4
            for part in re.findall(r"[a-z0-9]+", kw.lower()):
                if len(part) > 3 and part not in generic and re.search(rf"\b{re.escape(part)}\b", low):
                    hits += 2
        for part in re.findall(r"[a-z0-9]+", b["name"].lower()):
            if len(part) > 3 and part not in generic and re.search(rf"\b{re.escape(part)}\b", low):
                hits += 2
        if hits > best_hits:
            best_hits = hits
            best_board = b
    return best_board


def score_signal(item: dict, boards: list[dict], seasonal: dict, existing_token_sets: list[set[str]]) -> dict:
    blob = f"{item['title']} {item['summary']}".lower()
    board = map_to_best_board(blob, boards)

    buyer_hits = sum(1 for kw in BUYER_INTENT_KEYWORDS if kw in blob)
    trend_hits = sum(1 for kw in BREAKOUT_2026_TERMS if kw in blob)
    seasonal_boost = 15 if board["id"] in seasonal["board_boost"] else 0
    engagement = item.get("engagement_hint", 10)

    # Overlap penalty if we already covered a nearly identical topic
    toks = normalize_tokens(item["title"])
    max_overlap = 0.0
    for ex in existing_token_sets:
        if toks and ex:
            overlap = len(toks & ex) / max(1, min(len(toks), len(ex)))
            max_overlap = max(max_overlap, overlap)
    novelty_penalty = 25 if max_overlap >= 0.55 else 0

    raw_score = min(100, max(10, 22 + buyer_hits * 7 + trend_hits * 9 + seasonal_boost + min(20, engagement) - novelty_penalty))

    # Build a Nook & Clever adapted angle ready for content production
    clean_topic = re.sub(r"\s*[-|]\s*[^-|]+$", "", item["title"]).strip()
    adapted_angle = f"Renter-Friendly Weekend Guide: {clean_topic[:72]} (Under $45 + Supply List)"

    return {
        "conversion_score": raw_score,
        "source": item["source"],
        "raw_title": item["title"],
        "url": item["url"],
        "mapped_board_id": board["id"],
        "mapped_board_name": board["name"],
        "buyer_intent_hits": buyer_hits,
        "trend_2026_hits": trend_hits,
        "seasonal_match": board["id"] in seasonal["board_boost"],
        "novelty_warning": max_overlap >= 0.55,
        "adapted_nook_and_clever_angle": adapted_angle,
        "recommended_pin_templates": ["split_collage", "checklist_teaser", "editorial_band"],
    }


def run_trend_scout() -> None:
    boards = load_json(CONFIG_DIR / "boards.json")
    existing_projects = [load_json(p) for p in CONTENT_DIR.glob("*.json")]
    existing_token_sets = [normalize_tokens(f"{p['title']} {p['slug']}") for p in existing_projects]

    now = datetime.now(timezone.utc)
    target_window_date = now + timedelta(days=50)
    seasonal = SEASONAL_WINDOWS[now.month]

    print(f"[trend_scout] Scanning live US DIY/Home signals (Seasonal lead target: {target_window_date.strftime('%B %Y')})...")
    signals = fetch_editorial_rss() + fetch_reddit_signals()

    scored = [score_signal(s, boards, seasonal, existing_token_sets) for s in signals]
    # Deduplicate similar raw titles and keep highest-scoring non-duplicate ideas
    seen_titles = set()
    filtered = []
    for item in sorted(scored, key=lambda x: x["conversion_score"], reverse=True):
        key = re.sub(r"[^a-z0-9]", "", item["raw_title"].lower())[:42]
        if key in seen_titles:
            continue
        seen_titles.add(key)
        filtered.append(item)

    top_opportunities = [x for x in filtered if not x["novelty_warning"]][:12]

    # Always include 4 curated high-converting seasonal blueprints tailored directly to our 8 boards
    seasonal_blueprints = []
    for idx, theme in enumerate(seasonal["hot_themes"]):
        b = map_to_best_board(theme, boards)
        seasonal_blueprints.append(
            {
                "priority": idx + 1,
                "theme": theme,
                "board_id": b["id"],
                "board_name": b["name"],
                "suggested_title": f"{theme.title()}: 7 Renter-Friendly Ideas Under $35",
                "amazon_search_seed": f"https://www.amazon.com/s?k={quote_plus(theme + ' organizer')}",
                "recommended_templates": ["editorial_band", "checklist_teaser", "magazine_cover"],
            }
        )

    brief = {
        "generated_at_utc": now.isoformat(),
        "publish_lead_window": f"Target search wave ~{target_window_date.strftime('%B %Y')} (45-60 days ahead)",
        "seasonal_focus": seasonal["season_name"],
        "total_signals_scanned": len(signals),
        "published_projects_count": len(existing_projects),
        "seasonal_blueprints": seasonal_blueprints,
        "top_live_opportunities": top_opportunities,
    }

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    json_out = DATA_DIR / "weekly_trend_brief.json"
    json_out.write_text(json.dumps(brief, indent=2, ensure_ascii=False), encoding="utf-8")

    # Generate crisp human-readable Markdown brief
    md_lines = [
        "# Nook & Clever — Weekly Pinterest Trend Brief",
        "",
        f"- **Generated:** {now.strftime('%Y-%m-%d %H:%M UTC')}",
        f"- **Pinterest Lead-Time Focus:** {seasonal['season_name']} *(publish now to peak in {target_window_date.strftime('%B %Y')})*",
        f"- **Live Signals Scanned:** {len(signals)} posts across US editorial & Reddit communities",
        f"- **Published Guides Checked (Anti-Duplicate):** {len(existing_projects)}",
        "",
        "---",
        "",
        "## 1. Priority Seasonal Blueprints (Publish This Week)",
        "",
    ]
    for bp in seasonal_blueprints:
        md_lines.append(f"### {bp['priority']}. {bp['suggested_title']}")
        md_lines.append(f"- **Target Board:** {bp['board_name']}")
        md_lines.append(f"- **Pin Variety Rotation:** `{', '.join(bp['recommended_templates'])}`")
        md_lines.append(f"- **Amazon Affiliate Seed:** {bp['amazon_search_seed']}")
        md_lines.append("")

    md_lines.extend(
        [
            "---",
            "",
            "## 2. Top Live Trend Opportunities (Ranked by Conversion Score)",
            "",
        ]
    )
    if top_opportunities:
        for i, opp in enumerate(top_opportunities[:10], start=1):
            md_lines.append(
                f"### #{i} [{opp['conversion_score']}/100] {opp['raw_title']}"
            )
            md_lines.append(f"- **Source:** {opp['source']} — {opp['url']}")
            md_lines.append(f"- **Best Board Match:** {opp['mapped_board_name']}")
            md_lines.append(f"- **Nook & Clever Adaptation:** *{opp['adapted_nook_and_clever_angle']}*")
            md_lines.append(
                f"- **Signals:** Buyer Intent hits `{opp['buyer_intent_hits']}` | 2026 Trend hits `{opp['trend_2026_hits']}` | Seasonal Boost: `{'Yes' if opp['seasonal_match'] else 'No'}`"
            )
            md_lines.append("")
    else:
        md_lines.append("_No external RSS/Reddit feeds reachable right now; rely on the Seasonal Blueprints above and web search._")

    md_out = DOCS_DIR / "WEEKLY_BRIEF.md"
    md_out.write_text("\n".join(md_lines), encoding="utf-8")

    print(f"[trend_scout] Saved structured brief -> {json_out}")
    print(f"[trend_scout] Saved readable brief  -> {md_out}")
    print(f"[trend_scout] Top {len(top_opportunities)} novel high-conversion opportunities ready!")


if __name__ == "__main__":
    run_trend_scout()
