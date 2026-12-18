"""
AGENT 3 — Visual Retention & Hook Director (Nook & Clever Crew)
Audits every project's pins for thumb-stopping visual retention, template diversity,
and outbound-click CTR hooks (numbers, USD price anchors, renter/time hooks, mobile length).
Renders all varied PNG pins via Pin Studio (scripts/generate_pins.py) and mirrors them
into dist/pins/ so Pinterest RSS Auto-Publish & Rich Pins can serve the designed 1000x1500 graphics.
Writes handoff -> data/pipeline/03_visual_audit.json
"""

from __future__ import annotations

import json
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.generate_pins import generate_pins

CONTENT_DIR = ROOT / "content" / "projects"
OUTPUT_PINS_DIR = ROOT / "output" / "pins"
DIST_PINS_DIR = ROOT / "dist" / "pins"
PIPELINE_DIR = ROOT / "data" / "pipeline"

CTR_HOOK_TERMS = [
    "under $", "$", "renter", "no-drill", "landlord", "deposit", "supply list",
    "hack", "trick", "minute", "min", "hour", "hr", "weekend", "amazon",
    "step-by-step", "tutorial", "tiny", "small", "budget", "reset", "layout",
]


def load_json(path: Path):
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def score_pin_variant(variant: dict, unique_template: bool) -> dict:
    headline = variant.get("headline", "")
    sub = variant.get("subheadline", "")
    badge = variant.get("hook_badge", "")
    desc = variant.get("pin_description", "")
    alt = variant.get("alt_text", "")
    combined = f"{badge} {headline} {sub}".lower()

    score = 0
    checks = {}

    # 1. Numeric / USD price anchor (+25)
    has_number_or_price = bool(re.search(r"(\$\d+|\b\d+\b)", combined))
    checks["has_number_or_price_anchor"] = has_number_or_price
    if has_number_or_price:
        score += 25

    # 2. High-CTR value/curiosity hook (+25)
    hook_hits = sum(1 for t in CTR_HOOK_TERMS if t in combined)
    checks["ctr_hook_strength"] = hook_hits
    score += min(25, hook_hits * 9)

    # 3. Mobile readability length (+20)
    readable = 18 <= len(headline) <= 68
    checks["mobile_headline_length_ok"] = readable
    if readable:
        score += 20
    elif len(headline) <= 82:
        score += 12

    # 4. Template diversity (+15)
    checks["unique_template_for_url"] = unique_template
    if unique_template:
        score += 15

    # 5. SEO description & alt text quality (+15)
    seo_ok = len(desc) >= 140 and len(alt) >= 45
    checks["seo_description_and_alt_ok"] = seo_ok
    if seo_ok:
        score += 15

    recommendations = []
    if not has_number_or_price:
        recommendations.append("Add a concrete USD price ('$29') or list count ('7 Hacks') to boost CTR.")
    if not readable:
        recommendations.append(f"Trim headline ({len(headline)} chars) closer to 35-62 chars for mobile Pinterest feed.")
    if not unique_template:
        recommendations.append("Rotate to a different template so this URL never shows duplicate visuals.")
    if not seo_ok:
        recommendations.append("Expand pin_description (150-300 chars) and descriptive alt_text for Pinterest visual search.")

    return {
        "template": variant.get("template"),
        "headline": headline,
        "retention_ctr_score": score,
        "checks": checks,
        "recommendations": recommendations,
    }


def run(render: bool = True, tall: bool = False) -> dict:
    projects = [load_json(p) for p in sorted(CONTENT_DIR.glob("*.json"))]

    if render:
        generate_pins(tall=tall)

    # Mirror rendered PNG pins into dist/pins/ for Pin-optimized RSS auto-publishing
    if OUTPUT_PINS_DIR.exists():
        DIST_PINS_DIR.mkdir(parents=True, exist_ok=True)
        for stale in DIST_PINS_DIR.glob("*.png"):
            stale.unlink()
        for png in OUTPUT_PINS_DIR.glob("*.png"):
            shutil.copy2(png, DIST_PINS_DIR / png.name)

    template_distribution: dict[str, int] = {}
    project_audits = []
    all_scores = []

    for proj in projects:
        variants = proj.get("pin_variants", [])
        seen_tpls = set()
        variant_results = []
        for idx, v in enumerate(variants, start=1):
            tpl = v.get("template", "unknown")
            unique = tpl not in seen_tpls
            seen_tpls.add(tpl)
            template_distribution[tpl] = template_distribution.get(tpl, 0) + 1
            res = score_pin_variant(v, unique)
            res["variant_index"] = idx
            res["pin_file"] = f"output/pins/{proj['slug']}__v{idx}_{tpl}.png"
            res["exists_on_disk"] = (ROOT / res["pin_file"]).exists()
            variant_results.append(res)
            all_scores.append(res["retention_ctr_score"])

        project_audits.append(
            {
                "slug": proj["slug"],
                "variants_count": len(variants),
                "avg_ctr_score": round(sum(r["retention_ctr_score"] for r in variant_results) / max(1, len(variant_results)), 1),
                "variants": variant_results,
            }
        )

    avg_global = round(sum(all_scores) / max(1, len(all_scores)), 1)
    output = {
        "agent": "Agent 3 — Visual Retention & Hook Director",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "total_pins_audited": len(all_scores),
        "avg_retention_ctr_score": avg_global,
        "template_distribution": template_distribution,
        "mirrored_to_dist_pins": len(list(DIST_PINS_DIR.glob("*.png"))) if DIST_PINS_DIR.exists() else 0,
        "project_audits": project_audits,
    }

    PIPELINE_DIR.mkdir(parents=True, exist_ok=True)
    out_path = PIPELINE_DIR / "03_visual_audit.json"
    out_path.write_text(json.dumps(output, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[Agent 3: VisualDirector] Audited {len(all_scores)} pins (Avg CTR Score: {avg_global}/100) -> {out_path}")
    return output


if __name__ == "__main__":
    run(render=True)
