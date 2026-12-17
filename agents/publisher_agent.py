"""
AGENT 5 — Safe Pinterest Publisher & Scheduler (Nook & Clever Crew)
Enforces strict anti-ban Pinterest guardrails:
  - Hard cap: max 3-5 fresh pins/day
  - Minimum 7-day cooldown per destination URL (tracked in data/publish_ledger.json)
  - Never duplicates an already-published pin asset

Supports 3 sanctioned, zero-ban publishing modes:
  1. plan        (default): Validates queue, enforces cooldowns, writes 05_publish_queue.json
                            for native Pinterest Scheduler (using output/pinterest_schedule.csv)
                            or Pinterest Business RSS Auto-Publish (dist/pins-rss.xml).
  2. api-publish          : Publishes up to --max-pins eligible pins directly via the OFFICIAL
                            Pinterest REST API v5 using PINTEREST_ACCESS_TOKEN from env/.env.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agents.telegram_control import (
    can_send_throttled_alert,
    check_and_alert_low_inventory,
    mark_throttled_alert_sent,
)
from agents.telegram_notifier import send_telegram

CONFIG_DIR = ROOT / "config"
OUTPUT_DIR = ROOT / "output"
DATA_DIR = ROOT / "data"
PIPELINE_DIR = DATA_DIR / "pipeline"
LEDGER_PATH = DATA_DIR / "publish_ledger.json"

PINTEREST_API_BASE = "https://api.pinterest.com/v5"


def load_json(path: Path, default=None):
    if not path.exists():
        return default
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def pin_image_sha256(pin_image_file: str) -> str:
    """Compute SHA-256 of the rendered pin image to permanently block visual duplicates."""
    p = ROOT / pin_image_file
    if not p.exists():
        p = OUTPUT_DIR / "pins" / Path(pin_image_file).name
    if not p.exists() or not p.is_file():
        return ""
    return hashlib.sha256(p.read_bytes()).hexdigest()


def load_env_token() -> str | None:
    token = os.environ.get("PINTEREST_ACCESS_TOKEN", "").strip()
    if token:
        return token
    env_file = ROOT / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("PINTEREST_ACCESS_TOKEN="):
                val = line.split("=", 1)[1].strip().strip('"').strip("'")
                if val and not val.startswith("pina_YOUR"):
                    return val
    return None


def load_schedule_csv() -> list[dict]:
    csv_path = OUTPUT_DIR / "pinterest_schedule.csv"
    if not csv_path.exists():
        return []
    with csv_path.open("r", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def fetch_pinterest_boards(token: str) -> dict[str, str]:
    """Fetch user's Pinterest boards via official API v5 -> {lowercase_name: board_id}."""
    r = requests.get(
        f"{PINTEREST_API_BASE}/boards?page_size=100",
        headers={"Authorization": f"Bearer {token}"},
        timeout=15,
    )
    r.raise_for_status()
    items = r.json().get("items", [])
    return {b["name"].strip().lower(): b["id"] for b in items}


def publish_pin_via_api(token: str, board_id: str, row: dict, site_url: str) -> dict:
    pin_stem = Path(row["pin_image_file"]).stem
    public_image_url = f"{site_url.rstrip('/')}/pins/{pin_stem}.jpg"
    payload = {
        "board_id": board_id,
        "title": row["pin_title"][:100],
        "description": row["pin_description"][:500],
        "alt_text": row["alt_text"][:500],
        "link": row["destination_url"],
        "media_source": {
            "source_type": "image_url",
            "url": public_image_url,
        },
    }
    r = requests.post(
        f"{PINTEREST_API_BASE}/pins",
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        json=payload,
        timeout=20,
    )
    r.raise_for_status()
    return r.json()


def run(mode: str = "plan", max_pins: int = 3) -> dict:
    brand = load_json(CONFIG_DIR / "brand.json")
    safety = brand["pinterest_safety"]
    hard_cap = min(max_pins, int(safety["daily_fresh_pins_max"]))
    cooldown_days = int(safety["min_days_between_same_url"])
    site_url = brand["site_url"].rstrip("/")

    ledger = load_json(LEDGER_PATH, default={"published": []})
    published_entries = ledger.get("published", [])

    now = datetime.now(timezone.utc)
    today_str = now.strftime("%Y-%m-%d")
    published_today = sum(1 for e in published_entries if e.get("published_at_utc", "").startswith(today_str))
    published_files = {e["pin_image_file"] for e in published_entries}
    published_hashes = {e["image_sha256"] for e in published_entries if e.get("image_sha256")}

    # Map destination URL -> most recent published datetime
    last_url_pub: dict[str, datetime] = {}
    for e in published_entries:
        url = e.get("destination_url")
        ts = e.get("published_at_utc")
        if url and ts:
            dt = datetime.fromisoformat(ts)
            if url not in last_url_pub or dt > last_url_pub[url]:
                last_url_pub[url] = dt

    schedule = load_schedule_csv()
    eligible_batch = []
    skipped_reasons = []
    chosen_urls_this_batch = set()
    chosen_hashes_this_batch = set()

    remaining_today = max(0, hard_cap - published_today)

    for row in schedule:
        if len(eligible_batch) >= remaining_today:
            break
        pfile = row["pin_image_file"]
        dest = row["destination_url"]
        img_hash = pin_image_sha256(pfile)
        if pfile in published_files:
            continue
        if img_hash and (img_hash in published_hashes or img_hash in chosen_hashes_this_batch):
            skipped_reasons.append({"pin": pfile, "reason": "Duplicate image SHA-256 permanently blocked"})
            continue
        if dest in chosen_urls_this_batch:
            skipped_reasons.append({"pin": pfile, "reason": "Same URL already in today's safe batch"})
            continue
        if dest in last_url_pub and (now - last_url_pub[dest]) < timedelta(days=cooldown_days):
            days_left = cooldown_days - (now - last_url_pub[dest]).days
            skipped_reasons.append({"pin": pfile, "reason": f"URL cooldown active ({days_left}d remaining)"})
            continue
        row["image_sha256"] = img_hash
        eligible_batch.append(row)
        chosen_urls_this_batch.add(dest)
        if img_hash:
            chosen_hashes_this_batch.add(img_hash)

    api_results = []
    api_status = "not_requested"

    if mode == "api-publish":
        token = load_env_token()
        if not token:
            api_status = "missing_token_set_PINTEREST_ACCESS_TOKEN_in_env"
            msg = (
                "Publicação automática ignorada: `PINTEREST_ACCESS_TOKEN` não configurado nos Secrets/env.\n"
                "Se estiver usando só o RSS Auto-Publish do Pinterest, envie /pausar_pins para desativar este aviso."
            )
            print(f"[Agent 5: Publisher] {msg}")
            if can_send_throttled_alert("last_missing_token_alert_utc", cooldown_hours=24):
                if send_telegram(msg, level="WARN"):
                    mark_throttled_alert_sent("last_missing_token_alert_utc")
        else:
            api_status = "executed"
            try:
                board_lookup = fetch_pinterest_boards(token)
                for row in eligible_batch:
                    b_key = row["board_name"].strip().lower()
                    b_id = board_lookup.get(b_key)
                    if not b_id:
                        api_results.append({"pin": row["pin_image_file"], "status": "board_not_found_on_pinterest", "board": row["board_name"]})
                        send_telegram(
                            f"Board não encontrado no Pinterest: `{row['board_name']}`.\n"
                            f"Crie essa pasta com o nome exato para o bot conseguir publicar.",
                            level="WARN",
                        )
                        continue
                    res = publish_pin_via_api(token, b_id, row, site_url)
                    entry = {
                        "pin_image_file": row["pin_image_file"],
                        "image_sha256": row.get("image_sha256") or pin_image_sha256(row["pin_image_file"]),
                        "destination_url": row["destination_url"],
                        "board_name": row["board_name"],
                        "pinterest_pin_id": res.get("id"),
                        "published_at_utc": now.isoformat(),
                    }
                    published_entries.append(entry)
                    api_results.append({"pin": row["pin_image_file"], "status": "published", "pin_id": res.get("id")})
                    send_telegram(
                        f"Pin publicado no Pinterest!\n"
                        f"• Título: *{row['pin_title']}*\n"
                        f"• Board: `{row['board_name']}`\n"
                        f"• Template: `{row['template']}`\n"
                        f"• Destino: {row['destination_url']}",
                        level="SUCCESS",
                    )
                ledger["published"] = published_entries
                DATA_DIR.mkdir(parents=True, exist_ok=True)
                LEDGER_PATH.write_text(json.dumps(ledger, indent=2, ensure_ascii=False), encoding="utf-8")
            except Exception as exc:
                api_status = f"error: {exc}"
                send_telegram(f"Erro ao publicar no Pinterest API v5:\n`{exc}`", level="ERROR")
                raise

    output = {
        "agent": "Agent 5 — Safe Pinterest Publisher & Scheduler",
        "generated_at_utc": now.isoformat(),
        "mode": mode,
        "anti_ban_guardrails": {
            "daily_hard_cap": hard_cap,
            "published_today": published_today,
            "remaining_safe_slots_today": remaining_today,
            "url_cooldown_days": cooldown_days,
        },
        "automation_channels": {
            "native_rss_autopublish_url": f"{site_url}/pins-rss.xml",
            "bulk_schedule_csv": "output/pinterest_schedule.csv",
            "official_api_v5_status": api_status,
            "official_api_token_configured": bool(load_env_token()),
        },
        "total_scheduled_pins_ready": len(schedule),
        "next_safe_batch_today": eligible_batch,
        "api_publish_results": api_results,
        "cooldown_skips_count": len(skipped_reasons),
    }

    PIPELINE_DIR.mkdir(parents=True, exist_ok=True)
    out_path = PIPELINE_DIR / "05_publish_queue.json"
    out_path.write_text(json.dumps(output, indent=2, ensure_ascii=False), encoding="utf-8")

    if mode == "api-publish":
        try:
            inv_res = check_and_alert_low_inventory()
            output["inventory_alert"] = inv_res
            out_path.write_text(json.dumps(output, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception as exc:
            print(f"[Agent 5: Publisher] Low-inventory check warning: {exc}")

    print(
        f"[Agent 5: Publisher] Mode={mode} | Ready today: {len(eligible_batch)}/{hard_cap} safe pins "
        f"| RSS Feed: {site_url}/pins-rss.xml -> {out_path}"
    )
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Safe Pinterest Publisher & Scheduler Agent")
    parser.add_argument("--mode", choices=["plan", "api-publish"], default="plan")
    parser.add_argument("--max-pins", type=int, default=3, help="Max fresh pins to queue/publish today (capped at 5).")
    args = parser.parse_args()
    run(mode=args.mode, max_pins=args.max_pins)
