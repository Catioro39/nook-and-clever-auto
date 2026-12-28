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
RESERVE_DIR = ROOT / "content" / "reserve"
QUARANTINE_DIR = ROOT / "content" / "quarantine"
PHOTOS_DIR = ROOT / "assets" / "photos"
PIPELINE_DIR = ROOT / "data" / "pipeline"
TARGET_RESERVE_BUFFER = 2


def _file_sha256(path: Path) -> str:
    if not path.exists() or not path.is_file():
        return ""
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return h.hexdigest()


def _existing_hero_registry() -> tuple[set[str], set[str]]:
    """Return (used_relative_paths, used_sha256_hashes) across all live AND reserve projects."""
    used_paths: set[str] = set()
    used_hashes: set[str] = set()
    for folder in (CONTENT_DIR, RESERVE_DIR):
        if not folder.exists():
            continue
        for pfile in folder.glob("*.json"):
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


def count_reserve_guides() -> int:
    if not RESERVE_DIR.exists():
        return 0
    return len(list(RESERVE_DIR.glob("*.json")))


def promote_from_reserve(needed: int, today: str | None = None) -> list[dict]:
    """
    Move up to `needed` pre-built, Nano-Banana-photographed reserve guides from
    content/reserve/ -> content/projects/ prioritizing:
      1. Boards with the fewest live guides (fills empty boards first)
      2. Never repeating the previous day's board_id or v1 pin template back-to-back
    Updates published_date/updated_date to today so per-board RSS feeds publish them as fresh items.
    """
    if needed <= 0 or not RESERVE_DIR.exists():
        return []
    today = today or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    promoted: list[dict] = []

    live_hashes = set()
    board_counts: dict[str, int] = {}
    live_meta: list[tuple[str, str, str, str]] = []
    for pfile in CONTENT_DIR.glob("*.json") if CONTENT_DIR.exists() else []:
        try:
            d = load_json(pfile)
        except Exception:
            continue
        h = _file_sha256(ROOT / (d.get("hero_image") or ""))
        if h:
            live_hashes.add(h)
        bid = d.get("board_id") or ""
        if bid:
            board_counts[bid] = board_counts.get(bid, 0) + 1
        v1_tpl = (d.get("pin_variants") or [{}])[0].get("template", "")
        live_meta.append((d.get("published_date") or "", d.get("slug") or pfile.stem, bid, v1_tpl))

    live_meta.sort()
    last_board = live_meta[-1][2] if live_meta else ""
    last_v1_template = live_meta[-1][3] if live_meta else ""
    recent_templates = [m[3] for m in live_meta[-3:]]

    while len(promoted) < needed:
        candidates: list[tuple[tuple, Path, dict, str]] = []
        for rfile in sorted(RESERVE_DIR.glob("*.json")):
            try:
                proj = load_json(rfile)
            except Exception:
                continue
            slug = proj.get("slug") or rfile.stem
            if (CONTENT_DIR / f"{slug}.json").exists():
                continue
            hero_abs = ROOT / (proj.get("hero_image") or "")
            h = _file_sha256(hero_abs)
            if not h or h in live_hashes:
                print(f"[Agent 2.5: ReserveVault] Skipped reserve '{slug}' (missing or duplicate photo hash).")
                continue
            bid = proj.get("board_id") or ""
            v1_tpl = (proj.get("pin_variants") or [{}])[0].get("template", "")
            score = (
                1 if bid == last_board else 0,
                board_counts.get(bid, 0),
                1 if v1_tpl == last_v1_template else 0,
                recent_templates.count(v1_tpl),
                slug,
            )
            candidates.append((score, rfile, proj, h))

        if not candidates:
            break

        candidates.sort(key=lambda item: item[0])
        _, rfile, proj, h = candidates[0]
        slug = proj.get("slug") or rfile.stem
        target_file = CONTENT_DIR / f"{slug}.json"

        # Anti-repetition guard: never emit the exact same v1 template back-to-back on RSS
        variants = proj.get("pin_variants") or []
        if variants and variants[0].get("template") == last_v1_template:
            preferred = ("native_creator_overlay", "magazine_cover", "amazon_finds_grid", "shop_the_look_collage")
            swap_idx = None
            for pref in preferred:
                if pref == last_v1_template:
                    continue
                for i in range(1, len(variants)):
                    if variants[i].get("template") == pref:
                        swap_idx = i
                        break
                if swap_idx is not None:
                    break
            if swap_idx is not None:
                variants[0], variants[swap_idx] = variants[swap_idx], variants[0]
                proj["pin_variants"] = variants

        proj["published_date"] = today
        proj["updated_date"] = today
        CONTENT_DIR.mkdir(parents=True, exist_ok=True)
        target_file.write_text(json.dumps(proj, indent=2, ensure_ascii=False), encoding="utf-8")
        rfile.unlink(missing_ok=True)
        live_hashes.add(h)

        bid = proj["board_id"]
        v1_used = (proj.get("pin_variants") or [{}])[0].get("template", "")
        board_counts[bid] = board_counts.get(bid, 0) + 1
        last_board = bid
        last_v1_template = v1_used
        recent_templates = (recent_templates + [v1_used])[-3:]

        promoted.append(
            {
                "slug": slug,
                "title": proj["title"],
                "board_id": bid,
                "v1_template": v1_used,
                "text_model_used": "reserve_vault",
                "image_model_used": "nano_banana_reserve",
                "hero_image": proj["hero_image"],
                "promoted_from_reserve": True,
            }
        )
        print(
            f"[Agent 2.5: ReserveVault] Promoted reserve guide '{slug}' -> content/projects/ "
            f"(board={bid}, v1={v1_used})"
        )

    remaining = count_reserve_guides()
    if promoted:
        titles = "\n".join(f"• *{p['title']}* (`{p['board_id']}` | `{p.get('v1_template', '')}`)" for p in promoted)
        send_telegram(
            f"Publicado(s) *{len(promoted)} guia(s) verificado(s) do Cofre Reserva*:\n"
            f"{titles}\n\n"
            f"📦 Reservas restantes em `content/reserve/`: `{remaining}`"
            + ("\n⚠️ Estoque reserva ZERADO! Volte no Antigravity para reabastecer." if remaining == 0 else ""),
            level="WARN" if remaining < 7 else "INFO",
        )
    return promoted

VALID_TEMPLATES = {
    "editorial_band",
    "split_collage",
    "magazine_cover",
    "checklist_teaser",
    "bold_lower_third",
    "problem_solution_infographic",
    "shop_the_look_collage",
    "amazon_finds_grid",
    "native_creator_overlay",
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

SYSTEM_PROMPT = """You are the Senior Editorial DIY Writer for Nook & Clever (nookandclever.nookclever.workers.dev), a US small-space DIY, renter-friendly makeover, and home organization publication (Apartment Therapy / Domino tone).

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


def run(count: int = 2, reserve_target: int = TARGET_RESERVE_BUFFER) -> dict:
    boards = load_json(CONFIG_DIR / "boards.json")
    valid_board_ids = {b["id"] for b in boards}
    briefs_data = load_json(PIPELINE_DIR / "02_remodel_briefs.json")
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    produced = []
    reserved_added = []
    skipped = []

    used_hero_paths, used_hero_hashes = _existing_hero_registry()
    live_image_failed = False

    def _produce_one(brief: dict, dest_dir: Path) -> dict | None:
        nonlocal live_image_failed
        slug = brief["proposed_slug"]
        if (CONTENT_DIR / f"{slug}.json").exists() or (RESERVE_DIR / f"{slug}.json").exists():
            skipped.append({"slug": slug, "reason": "already_exists"})
            return None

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

        hero_rel = f"assets/photos/{slug}-hero.jpg"
        hero_abs = ROOT / hero_rel
        img_ok, img_model = generate_image_with_fallback(brief["photo_direction"], hero_abs)
        img_hash = _file_sha256(hero_abs) if img_ok else ""

        if not img_ok or hero_rel in used_hero_paths or not img_hash or img_hash in used_hero_hashes:
            if not img_ok:
                live_image_failed = True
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
            return None

        proj["hero_image"] = hero_rel
        used_hero_paths.add(hero_rel)
        used_hero_hashes.add(img_hash)

        dest_dir.mkdir(parents=True, exist_ok=True)
        out_file = dest_dir / f"{slug}.json"
        out_file.write_text(json.dumps(proj, indent=2, ensure_ascii=False), encoding="utf-8")
        item = {
            "slug": slug,
            "title": proj["title"],
            "board_id": proj["board_id"],
            "text_model_used": text_model,
            "image_model_used": img_model,
            "hero_image": proj["hero_image"],
        }
        print(f"[Agent 2.5: CloudProducer] Created {out_file.relative_to(ROOT)} (text={text_model}, img={img_model})")
        return item

    briefs = briefs_data.get("remodel_briefs", [])
    used_brief_slugs: set[str] = set()

    # Reserve-First: publish pre-vetted Nano-Banana + verified-ASIN guides from content/reserve/
    # cleanly without noisy 0-quota cloud retries or blurry Pollinations fallbacks.
    promoted_reserves = promote_from_reserve(needed=count, today=today) if count > 0 else []
    produced.extend(promoted_reserves)

    # Fall back to live cloud generation only if Reserve Vault did not cover the requested count
    if len(produced) < count:
        for brief in briefs:
            if len(produced) >= count:
                break
            used_brief_slugs.add(brief["proposed_slug"])
            item = _produce_one(brief, CONTENT_DIR)
            if item:
                produced.append(item)
            elif live_image_failed:
                break

        # Top up the Reserve Vault automatically whenever live generation succeeded
        if not live_image_failed and count_reserve_guides() < reserve_target:
            for brief in briefs:
                if count_reserve_guides() >= reserve_target:
                    break
                if brief["proposed_slug"] in used_brief_slugs:
                    continue
                item = _produce_one(brief, RESERVE_DIR)
                if item:
                    reserved_added.append(item)
                elif live_image_failed:
                    break

    report = {
        "agent": "Agent 2.5 — Autonomous Cloud Content Producer",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "requested_count": count,
        "produced_count": len(produced),
        "promoted_from_reserve_count": len(promoted_reserves),
        "reserve_added_count": len(reserved_added),
        "reserve_remaining_count": count_reserve_guides(),
        "produced": produced,
        "reserved_added": reserved_added,
        "skipped": skipped,
    }
    PIPELINE_DIR.mkdir(parents=True, exist_ok=True)
    out_path = PIPELINE_DIR / "02b_cloud_production.json"
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    live_created = [p for p in produced if not p.get("promoted_from_reserve")]
    if live_created:
        lines = "\n".join(
            f"• *{p['title']}*\n  Board: `{p['board_id']}` | Texto: `{p['text_model_used']}` | Foto: `{p['image_model_used']}`"
            for p in live_created
        )
        send_telegram(
            f"Fábrica semanal gerou *{len(live_created)} novos guias* automaticamente:\n{lines}\n"
            f"📦 Reservas prontas no cofre: `{count_reserve_guides()}`",
            level="SUCCESS",
        )
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Autonomous Cloud Content Producer (Gemini + Imagen)")
    parser.add_argument("--count", type=int, default=2, help="Number of new guides to generate this run.")
    args = parser.parse_args()
    run(count=args.count)
