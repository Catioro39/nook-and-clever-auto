"""
AGENT 2.5 — Autonomous Cloud Content Producer (Nook & Clever Crew)
Runs unattended in GitHub Actions (or locally with GEMINI_API_KEY):
  1. Reads Agent 2's remodeled blueprints (data/pipeline/02_remodel_briefs.json)
  2. Uses Gemini (with retry + exponential backoff + automatic model fallback) to write
     original, anti-slop en-US DIY project JSONs matching Nook & Clever's exact schema
  3. Generates unique 35mm editorial photography via Imagen / Gemini Image (with safe fallback)
  4. Validates schema integrity before saving to content/projects/<slug>.json
  5. Writes report -> data/pipeline/02b_cloud_production.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agents.gemini_client import generate_image_with_fallback, generate_json_with_fallback
from agents.telegram_notifier import send_telegram

CONFIG_DIR = ROOT / "config"
CONTENT_DIR = ROOT / "content" / "projects"
QUARANTINE_DIR = ROOT / "content" / "quarantine"
PHOTOS_DIR = ROOT / "assets" / "photos"
PIPELINE_DIR = ROOT / "data" / "pipeline"


def _file_sha256(path: Path) -> str:
    if not path.exists() or not path.is_file():
        return ""
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return h.hexdigest()


def _existing_hero_registry() -> tuple[set[str], set[str]]:
    """Return (used_relative_paths, used_sha256_hashes) across all live projects."""
    used_paths: set[str] = set()
    used_hashes: set[str] = set()
    if not CONTENT_DIR.exists():
        return used_paths, used_hashes
    for pfile in CONTENT_DIR.glob("*.json"):
        try:
            data = load_json(pfile)
        except Exception:
            continue
        rel = (data.get("hero_image") or "").strip()
        if rel:
            used_paths.add(rel)
            digest = _file_sha256(ROOT / rel)
            if digest:
                used_hashes.add(digest)
    return used_paths, used_hashes

VALID_TEMPLATES = {
    "editorial_band",
    "split_collage",
    "magazine_cover",
    "checklist_teaser",
    "bold_lower_third",
    "problem_solution_infographic",
}

FALLBACK_PHOTO_BY_BOARD = {
    "small-laundry-organization": "assets/photos/laundry-hero.jpg",
    "renter-kitchen-bath": "assets/photos/kitchen-hero.jpg",
    "weekend-micro-makeovers": "assets/photos/cool-blue-nook-hero.jpg",
    "ikea-thrift-flips": "assets/photos/fluted-cabinet-hero.jpg",
    "entryway-closet-hacks": "assets/photos/entryway-hero.jpg",
    "budget-wall-art-decor": "assets/photos/plaster-art-hero.jpg",
    "under-30-amazon-finds": "assets/photos/under-sink-bath-hero.jpg",
    "seasonal-home-resets": "assets/photos/organization-detail.jpg",
}

SYSTEM_PROMPT = """You are the Senior Editorial DIY Writer for Nook & Clever (nook-and-clever.netlify.app), a US small-space DIY, renter-friendly makeover, and home organization publication (Apartment Therapy / Domino tone).

Strict Editorial Rules:
1. Natural American English (en-US), USD prices ($), imperial measurements (inches, ft).
2. ZERO AI clichés. Never use: "elevate your space", "game-changer", "in today's fast-paced world", "transform your home effortlessly", "dive in", or "unleash".
3. Concrete practical value: exact inches/clearances, landlord-safe removal notes, honest mistakes to avoid.
4. Every guide must stay under $50 and be achievable in a weekend (20 min to 3 hours).
5. Return ONLY valid JSON matching the exact requested schema — no markdown commentary."""


def load_json(path: Path):
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def build_generation_prompt(brief: dict, boards: list[dict], today: str) -> str:
    board_ids = [b["id"] for b in boards]
    templates = [v["template"] for v in brief["pin_strategy_variants"]]
    supplies_hint = json.dumps(brief["monetizable_supplies"], indent=2)

    return f"""Create one complete, ORIGINAL Nook & Clever DIY project JSON for this remodeled brief:

- Remodeled Title Direction: {brief['remodeled_title']}
- Target Slug: {brief['proposed_slug']}
- Primary Board ID: {brief['target_board_id']} (choose a different secondary_board_id from: {board_ids})
- Budget Cap: {brief['budget_cap']}
- Published/Updated Date: {today}
- Suggested Amazon Supply Archetypes (adapt product names & exact queries to fit this specific project):
{supplies_hint}
- Required 3 Pin Variants MUST use these exact 3 distinct templates in order: {templates}

Return a single JSON object with EXACTLY these keys:
{{
  "slug": "{brief['proposed_slug']}",
  "title": "Compelling SEO title (55-78 chars, includes budget or count)",
  "short_title": "Short card title (24-42 chars)",
  "meta_description": "135-158 char crisp US meta description",
  "board_id": "{brief['target_board_id']}",
  "secondary_board_id": "another valid board_id from the list",
  "published_date": "{today}",
  "updated_date": "{today}",
  "hero_image": "assets/photos/{brief['proposed_slug']}-hero.jpg",
  "detail_image": "assets/photos/organization-detail.jpg",
  "trend_tag": "Short 2-4 word trend label",
  "specs": {{
    "budget": "{brief['budget_cap']}",
    "time": "e.g. 45 Minutes or 2 Hours",
    "difficulty": "Beginner",
    "renter_friendly": "e.g. 100% No-Drill or Easy Move-Out",
    "space_needed": "Concrete US dimensions in inches/ft"
  }},
  "intro": ["Paragraph 1 (concrete apartment problem)", "Paragraph 2 (smart under-$50 solution)"],
  "why_it_works": "2-sentence practical explanation",
  "supplies": [
    {{
      "name": "Specific US product name with size/spec",
      "price": "$XX",
      "why": "1 sentence explaining why this exact spec matters",
      "amazon_query": "specific amazon search terms",
      "amazon_url": ""
    }}
  ],
  "steps": [
    {{"heading": "1. Actionable Step Title", "body": "2-3 concrete sentences with inches/tips"}}
  ],
  "mistakes_to_avoid": ["Mistake 1", "Mistake 2", "Mistake 3"],
  "faqs": [
    {{"q": "Practical renter question 1?", "a": "Direct honest answer."}},
    {{"q": "Practical renter question 2?", "a": "Direct honest answer."}}
  ],
  "pin_variants": [
    {{
      "template": "{templates[0]}",
      "hook_badge": "UPPERCASE 2-4 WORDS WITH PRICE OR RENTER HOOK",
      "headline": "Mobile-readable 35-62 char punchy headline with price or number",
      "subheadline": "Short 35-65 char value hook",
      "checklist_items": ["Item 1 ($XX)", "Item 2 ($XX)", "Item 3 ($XX)", "Item 4 ($XX)"],
      "pin_title": "SEO Pinterest title (55-90 chars)",
      "pin_description": "180-280 char keyword-rich US Pinterest description with click CTA",
      "alt_text": "60-140 char visual description of the finished space"
    }}
  ]
}}

Requirements:
- Exactly 4 items in "supplies"
- 5 to 6 items in "steps"
- Exactly 3 items in "pin_variants" using templates {templates} (include "checklist_items" on any checklist_teaser variant, and concise "problem_text"/"solution_text" under 95 chars on any problem_solution_infographic variant)
- Every pin_variant headline MUST put the primary Pinterest search keyword right in the image text (for Pinterest OCR) AND include a USD price ($) or concrete number for high outbound CTR
- Every pin_description (220-360 chars) MUST highlight 4 to 6 concrete reader benefits + an open curiosity hook (e.g. "Step #4 saves 12 inches") + natural US Pinterest search phrases."""


def validate_project(proj: dict, valid_board_ids: set[str]) -> None:
    required = [
        "slug", "title", "short_title", "meta_description", "board_id",
        "specs", "intro", "why_it_works", "supplies", "steps",
        "mistakes_to_avoid", "faqs", "pin_variants",
    ]
    for key in required:
        if key not in proj or not proj[key]:
            raise ValueError(f"Missing required key: {key}")
    if proj["board_id"] not in valid_board_ids:
        raise ValueError(f"Invalid board_id: {proj['board_id']}")
    if proj.get("secondary_board_id") not in valid_board_ids:
        proj["secondary_board_id"] = "under-30-amazon-finds"
    if len(proj["supplies"]) < 3:
        raise ValueError("Need at least 3 supplies")
    if len(proj["steps"]) < 4:
        raise ValueError("Need at least 4 steps")
    if len(proj["pin_variants"]) < 3:
        raise ValueError("Need 3 pin_variants")
    for v in proj["pin_variants"]:
        if v.get("template") not in VALID_TEMPLATES:
            v["template"] = "editorial_band"


def run(count: int = 2) -> dict:
    boards = load_json(CONFIG_DIR / "boards.json")
    valid_board_ids = {b["id"] for b in boards}
    briefs_data = load_json(PIPELINE_DIR / "02_remodel_briefs.json")
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    produced = []
    skipped = []

    used_hero_paths, used_hero_hashes = _existing_hero_registry()

    for brief in briefs_data.get("remodel_briefs", []):
        if len(produced) >= count:
            break
        slug = brief["proposed_slug"]
        target_file = CONTENT_DIR / f"{slug}.json"
        if target_file.exists():
            skipped.append({"slug": slug, "reason": "already_exists"})
            continue

        print(f"[Agent 2.5: CloudProducer] Generating original guide for '{slug}'...")
        prompt = build_generation_prompt(brief, boards, today)
        proj, text_model = generate_json_with_fallback(prompt, system_instruction=SYSTEM_PROMPT)
        proj["slug"] = slug
        proj["published_date"] = today
        proj["updated_date"] = today
        proj["detail_image"] = (
            "assets/photos/diy-supplies-flatlay.jpg"
            if brief["target_board_id"] in ("renter-kitchen-bath", "ikea-thrift-flips", "budget-wall-art-decor")
            else "assets/photos/organization-detail.jpg"
        )
        validate_project(proj, valid_board_ids)

        # Generate unique editorial hero photo via Nano Banana / Imagen / Flux
        # HARD GUARDRAIL: Never reuse an existing guide's photo or duplicate SHA-256 hash.
        hero_rel = f"assets/photos/{slug}-hero.jpg"
        hero_abs = ROOT / hero_rel
        img_ok, img_model = generate_image_with_fallback(brief["photo_direction"], hero_abs)
        img_hash = _file_sha256(hero_abs) if img_ok else ""

        if not img_ok or hero_rel in used_hero_paths or not img_hash or img_hash in used_hero_hashes:
            reason = (
                "image_generation_unavailable_no_duplicate_fallback"
                if not img_ok
                else "duplicate_image_hash_blocked"
            )
            proj["hero_image"] = hero_rel
            QUARANTINE_DIR.mkdir(parents=True, exist_ok=True)
            q_file = QUARANTINE_DIR / f"{slug}.json"
            q_file.write_text(json.dumps(proj, indent=2, ensure_ascii=False), encoding="utf-8")
            skipped.append({"slug": slug, "reason": reason, "quarantined_to": str(q_file.relative_to(ROOT))})
            print(f"[Agent 2.5: CloudProducer] BLOCKED '{slug}' ({reason}) -> {q_file.name}")
            send_telegram(
                f"Trava anti-duplicata segurou o guia `{slug}` em quarentena.\n"
                f"Motivo: `{reason}` (nenhuma foto repetida foi usada).",
                level="WARN",
            )
            continue

        proj["hero_image"] = hero_rel
        used_hero_paths.add(hero_rel)
        used_hero_hashes.add(img_hash)

        CONTENT_DIR.mkdir(parents=True, exist_ok=True)
        target_file.write_text(json.dumps(proj, indent=2, ensure_ascii=False), encoding="utf-8")
        produced.append(
            {
                "slug": slug,
                "title": proj["title"],
                "board_id": proj["board_id"],
                "text_model_used": text_model,
                "image_model_used": img_model,
                "hero_image": proj["hero_image"],
            }
        )
        print(f"[Agent 2.5: CloudProducer] Created {target_file.name} (text={text_model}, img={img_model})")

    report = {
        "agent": "Agent 2.5 — Autonomous Cloud Content Producer",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "requested_count": count,
        "produced_count": len(produced),
        "produced": produced,
        "skipped": skipped,
    }
    PIPELINE_DIR.mkdir(parents=True, exist_ok=True)
    out_path = PIPELINE_DIR / "02b_cloud_production.json"
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    if produced:
        lines = "\n".join(
            f"• *{p['title']}*\n  Board: `{p['board_id']}` | Texto: `{p['text_model_used']}` | Foto: `{p['image_model_used']}`"
            for p in produced
        )
        send_telegram(
            f"Fábrica semanal gerou *{len(produced)} novos guias* automaticamente:\n{lines}",
            level="SUCCESS",
        )
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Autonomous Cloud Content Producer (Gemini + Imagen)")
    parser.add_argument("--count", type=int, default=2, help="Number of new guides to generate this run.")
    args = parser.parse_args()
    run(count=args.count)
