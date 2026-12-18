"""
AGENT 2 — Remodel & Conversion Architect (Nook & Clever Crew)
Reads Agent 1's trend queue (data/pipeline/01_trend_queue.json) and remodels the top 4
opportunities into ORIGINAL Nook & Clever conversion blueprints — never copying sources.
Each remodel blueprint specifies:
  - Unique small-space / renter-friendly editorial angle (under $50)
  - 3 high-CTR click-driving Pin hook concepts across distinct visual templates
  - 4 concrete Amazon Associates product categories + affiliate search links
  - SEO slug, target board, and exact anti-slop requirements
Writes handoff -> data/pipeline/02_remodel_briefs.json
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote_plus

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
PIPELINE_DIR = ROOT / "data" / "pipeline"

# High-converting Amazon supply kits mapped by board so every remodeled idea starts with real monetizable items
BOARD_SUPPLY_ARCHETYPES = {
    "small-laundry-organization": [
        ("Slim 5-Inch Rolling Gap Utility Cart", "$19", "slim 5 inch rolling laundry cart"),
        ("Magnetic Washer Side Shelf & Lint Bin", "$15", "magnetic washer side shelf lint bin"),
        ("Wire Shelf Snap-On PVC Covers", "$16", "wire shelf covers renter friendly"),
        ("Water Hyacinth Baskets with Clip Labels", "$24", "water hyacinth storage baskets clip labels"),
    ],
    "renter-kitchen-bath": [
        ("Thick Waterproof Peel-and-Stick Tile / Contact Paper", "$26", "peel and stick tile backsplash renter friendly"),
        ("No-Drill Adhesive Shower / Bath Organizer Rack", "$18", "no drill adhesive bathroom organizer matte black"),
        ("Delicate-Surface Painter's Tape (Deposit Barrier)", "$7", "frogtape delicate surface yellow painters tape"),
        ("Brushed Brass Cabinet Hardware Pack", "$19", "brushed brass cabinet pulls 3 inch"),
    ],
    "weekend-micro-makeovers": [
        ("Unfinished Wood Scalloped / Fluted Trim Molding", "$16", "wooden scalloped trim molding diy"),
        ("Matte Paint Sample + 4-Inch Block Brush Kit", "$18", "4 inch natural bristle block paint brush"),
        ("Warm 2700K Plug-In Sconce / Reading Lamp", "$28", "plug in brass wall sconce warm bulb renter"),
        ("Removable Peel-and-Stick Accent Wallpaper", "$24", "removable textured linen peel and stick wallpaper"),
    ],
    "ikea-thrift-flips": [
        ("Flexible Oak Fluted Wood Pole Wrap Sheet", "$24", "flexible oak wood tambour pole wrap"),
        ("Matte Water-Based Polycrylic Clear Sealer", "$9", "minwax polycrylic matte clear finish"),
        ("Brushed Brass Half-Moon or Bar Pulls", "$12", "brushed brass half moon cabinet pulls"),
        ("Liquid Deglosser & 220-Grit Sanding Sponges", "$11", "fine sanding sponge pack liquid deglosser"),
    ],
    "entryway-closet-hacks": [
        ("Closet Rod Extender (Doubles Hanging Space)", "$15", "closet rod extender double hanging space"),
        ("Clear Acrylic Closet Shelf Dividers (4-Pack)", "$18", "clear acrylic shelf dividers closet"),
        ("Slim Velvet Non-Slip Hangers (30-Pack)", "$17", "slim velvet non slip hangers beige"),
        ("Natural Oak Shaker Wall Peg Rail", "$17", "natural oak shaker peg rail 24 inch"),
    ],
    "budget-wall-art-decor": [
        ("Lightweight Pre-Mixed Drywall Joint Compound", "$7", "lightweight drywall joint compound quart"),
        ("1/4-Inch Notched Tile Spreader Trowel", "$5", "1/4 inch notched plastic tile trowel"),
        ("Thrifted / Value Stretched Canvas Pack", "$12", "large stretched blank canvas 24x36"),
        ("16-lb Heavy-Duty Command Picture Strips", "$8", "command picture hanging strips 16 lb"),
    ],
    "under-30-amazon-finds": [
        ("2-Tier Clear L-Shaped Pull-Out Organizer", "$19", "L shaped 2 tier pull out organizer clear"),
        ("9-Inch Non-Slip Clear Pantry Turntable", "$11", "clear lazy susan turntable pantry fridge"),
        ("Under-Shelf Slide-In Wire Storage Basket", "$14", "under shelf wire storage basket pantry"),
        ("Silicone Waterproof Cabinet Drip Liner", "$13", "silicone waterproof under sink cabinet mat"),
    ],
    "seasonal-home-resets": [
        ("16 oz Amber Glass Spray Bottles with Labels (Set of 3)", "$16", "amber glass spray bottles 16 oz waterproof labels"),
        ("Collapsible Cleaning Caddy with Handle", "$15", "cleaning caddy organizer under sink handle"),
        ("Waffle-Weave Microfiber Cleaning Cloths (12-Pack)", "$12", "waffle weave microfiber cleaning cloths neutral"),
        ("Stackable Clear Seasonal Storage Bins with Lids", "$24", "clear stackable storage bins latching lids"),
    ],
}

TEMPLATE_ROTATIONS = [
    ["shop_the_look_collage", "native_creator_overlay", "amazon_finds_grid"],
    ["native_creator_overlay", "shop_the_look_collage", "magazine_cover"],
    ["amazon_finds_grid", "shop_the_look_collage", "checklist_teaser"],
    ["shop_the_look_collage", "problem_solution_infographic", "native_creator_overlay"],
]


def load_json(path: Path):
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def slugify(text: str) -> str:
    clean = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return clean[:58].rstrip("-")


def clean_headline(raw: str) -> str:
    # Remove publisher suffixes separated by spaces (e.g. " - Apartment Therapy" or " | Real Simple"), preserving hyphenated words
    cleaned = re.sub(r"\s+[-|–—]\s+[A-Za-z0-9 &'.]+$", "", raw).strip()
    return cleaned


def run() -> dict:
    brand = load_json(CONFIG_DIR / "brand.json")
    trend_data = load_json(PIPELINE_DIR / "01_trend_queue.json")
    tag = brand["monetization"]["amazon_associates_tag"]
    site_url = brand["site_url"].rstrip("/")

    # Select top 4 diverse candidates (preferring distinct boards!)
    selected = []
    used_boards = set()
    for item in trend_data.get("blended_priority_queue", []):
        if item["board_id"] not in used_boards:
            selected.append(item)
            used_boards.add(item["board_id"])
        if len(selected) >= 4:
            break
    if len(selected) < 4:
        for item in trend_data.get("blended_priority_queue", []):
            if item not in selected:
                selected.append(item)
            if len(selected) >= 4:
                break

    briefs = []
    for idx, item in enumerate(selected):
        base_topic = clean_headline(item["raw_title"])
        budget = item.get("budget_target", "$35")
        slug = slugify(f"{base_topic}-under-{budget.replace('$', '')}")
        board_id = item["board_id"]
        tpls = TEMPLATE_ROTATIONS[idx % len(TEMPLATE_ROTATIONS)]

        raw_supplies = BOARD_SUPPLY_ARCHETYPES.get(board_id, BOARD_SUPPLY_ARCHETYPES["under-30-amazon-finds"])
        supplies = [
            {
                "name": name,
                "est_price": price,
                "amazon_affiliate_url": f"https://www.amazon.com/s?k={quote_plus(query)}&tag={tag}",
            }
            for name, price, query in raw_supplies
        ]

        remodel_title = f"{base_topic}: Renter-Friendly Weekend Guide Under {budget}"
        if len(remodel_title) > 84:
            remodel_title = f"{base_topic[:54].rstrip()} (Renter-Safe DIY Under {budget})"

        pin_angles = [
            {
                "variant": 1,
                "template": tpls[0],
                "hook_type": "Budget + Curiosity / Result",
                "hook_badge": f"RENTER-SAFE • UNDER {budget}",
                "suggested_headline": f"{base_topic[:48].rstrip()} Under {budget}",
                "cta_goal": "Click for exact dimensions + landlord-safe steps",
            },
            {
                "variant": 2,
                "template": tpls[1],
                "hook_type": "Supply Checklist / Buyer Intent",
                "hook_badge": "4-ITEM AMAZON LIST",
                "suggested_headline": f"Exact {budget} Supply List for This Weekend Reset",
                "cta_goal": "High-intent Amazon Associates click-through",
            },
            {
                "variant": 3,
                "template": tpls[2],
                "hook_type": "Mistake Prevention / Time Hook",
                "hook_badge": "60-MINUTE WEEKEND WIN",
                "suggested_headline": f"Stop Wasting Space: Try This {budget} Layout",
                "cta_goal": "Maximize saves + outbound clicks to full tutorial",
            },
        ]

        briefs.append(
            {
                "priority": idx + 1,
                "signal_type": item["signal_type"],
                "source_inspiration": item["raw_title"],
                "conversion_score": item["score"],
                "proposed_slug": slug,
                "target_url": f"{site_url}/projects/{slug}.html",
                "target_board_id": board_id,
                "target_board_name": item["board_name"],
                "remodeled_title": remodel_title,
                "budget_cap": budget,
                "conversion_mechanics": {
                    "renter_safety_required": True,
                    "imperial_measurements_required": True,
                    "mistakes_to_avoid_count": 3,
                    "min_affiliate_supplies": 4,
                },
                "monetizable_supplies": supplies,
                "pin_strategy_variants": pin_angles,
                "photo_direction": (
                    f"Vertical 2:3 natural daylight 35mm DSLR apartment interior photo showing the completed "
                    f"'{base_topic}' in warm Nook & Clever palette (light oak, warm cream, terracotta/sage accents, zero text)."
                ),
            }
        )

    output = {
        "agent": "Agent 2 — Remodel & Conversion Architect",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "briefs_count": len(briefs),
        "remodel_briefs": briefs,
    }

    out_path = PIPELINE_DIR / "02_remodel_briefs.json"
    out_path.write_text(json.dumps(output, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[Agent 2: RemodelArchitect] Remodeled {len(briefs)} high-conversion briefs -> {out_path}")
    return output


if __name__ == "__main__":
    run()
