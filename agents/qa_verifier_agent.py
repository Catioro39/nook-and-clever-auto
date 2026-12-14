"""
AGENT QA — Editorial Sense & Multimodal Vision Verifier (Nook & Clever Crew)
Runs right before rendering pins and deploying to Netlify to block nonsense guides or
mismatched/glitched AI photos from ever going live:
  1. Deterministic Editorial & Technical Gate (always runs, even offline):
     - Verifies hero photo exists, is valid image >= 400px, and not corrupted
     - Checks anti-AI-slop cliché banlist
     - Verifies realistic budget, concrete steps, supplies, and valid pin templates
  2. Multimodal Gemini Vision Gate (when GEMINI_API_KEY is available):
     - Inspects the ACTUAL hero image alongside the article title, supplies, and steps
     - Scores `photo_matches_topic` (0-100), `article_makes_sense` (0-100), `visual_quality` (0-100)
     - Auto-heals: if photo does not match topic (score < 70), regenerates the photo ONCE
       with a corrected visual prompt and re-verifies it
     - Quarantine: if a guide still fails sense or photo verification, moves it to
       `content/quarantine/<slug>.json` so it NEVER publishes, and alerts Telegram!
Writes handoff -> data/pipeline/02c_qa_verification.json
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agents.gemini_client import generate_image_with_fallback, generate_vision_json_with_fallback
from agents.telegram_notifier import send_telegram

CONTENT_DIR = ROOT / "content" / "projects"
QUARANTINE_DIR = ROOT / "content" / "quarantine"
PIPELINE_DIR = ROOT / "data" / "pipeline"

BANNED_CLICHES = [
    "in today's fast-paced world",
    "elevate your space",
    "game-changer",
    "transform your home effortlessly",
    "dive in",
    "unleash your creativity",
]

VISION_SYSTEM_PROMPT = """You are a strict Editor-in-Chief & Photo Director for a US home DIY & organization magazine (Nook & Clever).
Inspect the attached photograph AND read the DIY guide summary carefully.
Be ruthless against AI nonsense:
- Does the photo actually match the room/project in the title? (e.g., if the title says 'Laundry Room', a living room or random kitchen fails!)
- Does the photo have weird AI artifacts, garbled text, floating objects, or look off-topic?
- Do the DIY steps and supplies physically make sense and stay safe/realistic for renters?
Return ONLY valid JSON."""


def load_json(path: Path):
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def has_gemini_key() -> bool:
    if os.environ.get("GEMINI_API_KEY", "").strip():
        return True
    env_file = ROOT / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("GEMINI_API_KEY="):
                val = line.split("=", 1)[1].strip().strip('"').strip("'")
                if val and not val.startswith("YOUR_"):
                    return True
    return False


def deterministic_check(proj: dict) -> tuple[bool, list[str]]:
    issues: list[str] = []
    hero_rel = proj.get("hero_image", "")
    hero_path = ROOT / hero_rel

    if not hero_rel or not hero_path.exists():
        issues.append(f"Missing hero image: {hero_rel}")
    else:
        try:
            with Image.open(hero_path) as im:
                w, h = im.size
                if w < 400 or h < 400:
                    issues.append(f"Hero image too small ({w}x{h})")
        except Exception as exc:
            issues.append(f"Corrupted hero image ({exc})")

    full_text = json.dumps(proj, ensure_ascii=False).lower()
    for cliche in BANNED_CLICHES:
        if cliche in full_text:
            issues.append(f"Contains banned AI cliché: '{cliche}'")

    if len(proj.get("supplies", [])) < 3:
        issues.append("Fewer than 3 supplies")
    if len(proj.get("steps", [])) < 4:
        issues.append("Fewer than 4 actionable steps")
    if not re.search(r"\$\d+", str(proj.get("specs", {}).get("budget", ""))):
        issues.append("Missing numeric USD budget in specs")

    return len(issues) == 0, issues


def run_vision_audit(proj: dict) -> tuple[dict, str]:
    hero_path = ROOT / proj["hero_image"]
    supplies_str = ", ".join(s.get("name", "") for s in proj.get("supplies", []))
    steps_str = " | ".join(s.get("heading", "") for s in proj.get("steps", []))

    prompt = f"""Audit this DIY article + its hero photograph:
- Title: {proj['title']}
- Meta: {proj['meta_description']}
- Budget: {proj['specs'].get('budget')} | Renter Status: {proj['specs'].get('renter_friendly')}
- Supplies: {supplies_str}
- Steps: {steps_str}

Return strict JSON:
{{
  "photo_matches_topic": 0-100,
  "article_makes_sense": 0-100,
  "visual_quality": 0-100,
  "has_garbled_text_or_artifacts": true or false,
  "verdict": "APPROVE" | "REGENERATE_PHOTO" | "REJECT",
  "reason": "1 concise sentence explaining your judgment",
  "corrected_photo_prompt": "If verdict is REGENERATE_PHOTO, write a concrete 35mm DSLR daylight apartment photo prompt with zero text that fixes the mismatch; otherwise empty string"
}}"""
    return generate_vision_json_with_fallback(prompt, hero_path, system_instruction=VISION_SYSTEM_PROMPT)


def quarantine_project(proj_file: Path, reason: str) -> Path:
    QUARANTINE_DIR.mkdir(parents=True, exist_ok=True)
    dest = QUARANTINE_DIR / proj_file.name
    shutil.move(str(proj_file), str(dest))
    send_telegram(
        f"Agente Verificador BLOQUEOU e colocou em quarentena o guia `{proj_file.stem}` antes de ir ao ar.\n"
        f"Motivo: {reason}\nArquivo movido para `content/quarantine/{proj_file.name}`.",
        level="WARN",
    )
    return dest


def run(only_slugs: list[str] | None = None, enable_vision: bool = True) -> dict:
    project_files = sorted(CONTENT_DIR.glob("*.json"))
    if only_slugs:
        slug_set = set(only_slugs)
        project_files = [p for p in project_files if p.stem in slug_set]

    vision_available = enable_vision and has_gemini_key()
    results = []
    approved_count = 0
    healed_count = 0
    quarantined_count = 0

    for pfile in project_files:
        proj = load_json(pfile)
        det_ok, det_issues = deterministic_check(proj)

        entry = {
            "slug": proj["slug"],
            "deterministic_ok": det_ok,
            "deterministic_issues": det_issues,
            "vision_checked": False,
            "verdict": "APPROVE" if det_ok else "REJECT",
            "reason": "Passed deterministic editorial & image integrity checks." if det_ok else "; ".join(det_issues),
        }

        if not det_ok:
            quarantine_project(pfile, entry["reason"])
            quarantined_count += 1
            results.append(entry)
            continue

        if vision_available:
            try:
                audit, model_used = run_vision_audit(proj)
                entry["vision_checked"] = True
                entry["vision_model"] = model_used
                entry["vision_scores"] = {
                    "photo_matches_topic": audit.get("photo_matches_topic", 0),
                    "article_makes_sense": audit.get("article_makes_sense", 0),
                    "visual_quality": audit.get("visual_quality", 0),
                    "has_artifacts": audit.get("has_garbled_text_or_artifacts", False),
                }
                verdict = str(audit.get("verdict", "APPROVE")).upper()
                reason = audit.get("reason", "")

                # Enforce hard numeric thresholds even if model was lenient
                if int(audit.get("article_makes_sense", 100)) < 65:
                    verdict = "REJECT"
                elif int(audit.get("photo_matches_topic", 100)) < 70 or audit.get("has_garbled_text_or_artifacts"):
                    verdict = "REGENERATE_PHOTO"

                # Self-heal once if the photo was off-topic/glitched
                if verdict == "REGENERATE_PHOTO":
                    fix_prompt = (
                        audit.get("corrected_photo_prompt")
                        or f"Vertical 2:3 natural daylight 35mm DSLR interior photo accurately showing {proj['title']}, warm realistic US apartment, zero text, zero watermarks."
                    )
                    # Always write regenerated photo to this guide's own dedicated path (never overwrite shared library photos!)
                    dedicated_rel = f"assets/photos/{proj['slug']}-hero.jpg"
                    hero_abs = ROOT / dedicated_rel
                    ok_regen, regen_model = generate_image_with_fallback(fix_prompt, hero_abs, fast_retry=True)
                    if ok_regen:
                        proj["hero_image"] = dedicated_rel
                        pfile.write_text(json.dumps(proj, indent=2, ensure_ascii=False), encoding="utf-8")
                        audit2, _ = run_vision_audit(proj)
                        entry["rechecked_after_photo_fix"] = audit2
                        if int(audit2.get("photo_matches_topic", 0)) >= 70 and not audit2.get("has_garbled_text_or_artifacts"):
                            verdict = "APPROVE"
                            healed_count += 1
                            reason = f"Photo auto-regenerated ({regen_model}) and passed re-verification."
                            send_telegram(
                                f"Agente Verificador detectou foto fora do tema em `{proj['slug']}`, regerou automaticamente ({regen_model}) e aprovou!",
                                level="INFO",
                            )
                        else:
                            verdict = "REJECT"
                            reason = f"Photo still mismatched after regeneration: {audit2.get('reason', '')}"
                    else:
                        verdict = "REJECT"
                        reason = f"Photo mismatched ({reason}) and regeneration unavailable."

                entry["verdict"] = verdict
                entry["reason"] = reason

                if verdict == "REJECT":
                    quarantine_project(pfile, reason)
                    quarantined_count += 1
                else:
                    approved_count += 1
            except Exception as exc:
                # Never falsely delete a valid article if Vision API has a transient outage
                entry["vision_error"] = str(exc)
                entry["verdict"] = "APPROVE_DETERMINISTIC_ONLY"
                entry["reason"] = f"Vision API unavailable ({exc}); passed deterministic checks."
                approved_count += 1
                send_telegram(
                    f"Aviso no Agente Verificador: Vision API indisponível para `{proj['slug']}` ({exc}). Aprovado apenas por checagem estrutural.",
                    level="WARN",
                )
        else:
            approved_count += 1

        results.append(entry)

    report = {
        "agent": "Agent QA — Editorial Sense & Vision Verifier",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "vision_enabled": vision_available,
        "total_checked": len(results),
        "approved": approved_count,
        "auto_healed_photos": healed_count,
        "quarantined": quarantined_count,
        "checks": results,
    }

    PIPELINE_DIR.mkdir(parents=True, exist_ok=True)
    out_path = PIPELINE_DIR / "02c_qa_verification.json"
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(
        f"[Agent QA: Verifier] Checked {len(results)} guides (Vision={vision_available}) -> "
        f"Approved={approved_count}, Healed={healed_count}, Quarantined={quarantined_count} -> {out_path}"
    )
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Editorial Sense & Multimodal Vision Verifier")
    parser.add_argument("--slugs", nargs="*", default=None, help="Verify only specific project slugs.")
    parser.add_argument("--no-vision", action="store_true", help="Run deterministic checks only.")
    args = parser.parse_args()
    run(only_slugs=args.slugs, enable_vision=not args.no_vision)
