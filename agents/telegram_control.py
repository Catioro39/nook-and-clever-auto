"""
Telegram Remote Control for Nook & Clever Autonomous Cloud Crew.
Zero-dependency (Python stdlib only) so GitHub Actions can evaluate Telegram commands
in <1 second BEFORE installing Playwright/Chromium/FFmpeg.

Reads TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID from environment or local .env.
Updates config/autopilot.json and enforces pause gates for 'weekly' and 'daily' workflows.

Supported commands (from the authorized chat only):
  /pausar          - Pauses both weekly guide generation and daily API publishing
  /pausar_semanal  - Pauses only the weekly guide/pin factory
  /pausar_pins     - Pauses only the daily Pinterest API publisher
  /retomar         - Resumes all paused automations
  /status          - Reports current autopilot state and inventory counts
  /estoque         - Reports pins queue, reserve guides, direct ASIN links & photos
  /ajuda           - Shows available commands
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AUTOPILOT_PATH = ROOT / "config" / "autopilot.json"
CONTENT_DIR = ROOT / "content" / "projects"
RESERVE_DIR = ROOT / "content" / "reserve"
SCHEDULE_CSV = ROOT / "output" / "pinterest_schedule.csv"
LEDGER_PATH = ROOT / "data" / "publish_ledger.json"
AMAZON_LINKS_PATH = ROOT / "config" / "amazon_links.json"
SUPPLIES_IMG_DIR = ROOT / "assets" / "images" / "supplies"

DEFAULT_STATE = {
    "paused": False,
    "pause_weekly": False,
    "pause_daily_publish": False,
    "last_update_id": 0,
    "updated_at_utc": "",
    "updated_by_command": "",
    "last_low_stock_alert_utc": "",
    "last_missing_token_alert_utc": "",
    "last_pin_style_review_utc": "",
}


def _get_env(key: str) -> str:
    val = os.environ.get(key, "").strip()
    if val:
        return val
    env_file = ROOT / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith(f"{key}="):
                raw = line.split("=", 1)[1].strip().strip('"').strip("'")
                if raw and not raw.startswith("YOUR_"):
                    return raw
    return ""


def load_state(path: Path = AUTOPILOT_PATH) -> dict:
    if not path.exists():
        return dict(DEFAULT_STATE)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        merged = dict(DEFAULT_STATE)
        merged.update(data)
        return merged
    except Exception:
        return dict(DEFAULT_STATE)


def save_state(state: dict, path: Path = AUTOPILOT_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _tg_call(token: str, method: str, payload: dict | None = None) -> dict | None:
    url = f"https://api.telegram.org/bot{token}/{method}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method="POST" if data else "GET")
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        print(f"[TelegramControl] API call '{method}' failed: {exc}")
        return None


def send_reply(token: str, chat_id: str, text: str) -> bool:
    if not token or not chat_id:
        return False
    res = _tg_call(
        token,
        "sendMessage",
        {
            "chat_id": chat_id,
            "text": text[:4000],
            "disable_web_page_preview": True,
        },
    )
    return bool(res and res.get("ok"))


def collect_inventory_metrics() -> dict:
    """Compute live counts for pins queue, reserve guides, direct Amazon links, and 512x512 product photos."""
    guides_files = sorted(CONTENT_DIR.glob("*.json")) if CONTENT_DIR.exists() else []
    reserve_files = sorted(RESERVE_DIR.glob("*.json")) if RESERVE_DIR.exists() else []
    guides_count = len(guides_files)
    reserve_count = len(reserve_files)

    published_files: set[str] = set()
    if LEDGER_PATH.exists():
        try:
            ledger = json.loads(LEDGER_PATH.read_text(encoding="utf-8"))
            for row in ledger.get("published", []):
                pfile = (row.get("pin_image_file") or "").strip()
                if pfile:
                    published_files.add(pfile)
        except Exception:
            pass

    scheduled_rows: list[dict] = []
    if SCHEDULE_CSV.exists():
        try:
            with SCHEDULE_CSV.open("r", encoding="utf-8", newline="") as fh:
                scheduled_rows = list(csv.DictReader(fh))
        except Exception:
            scheduled_rows = []

    total_pins_scheduled = len(scheduled_rows)
    unpublished_pins = sum(
        1
        for r in scheduled_rows
        if (r.get("pin_image_file") or "").strip() not in published_files
    )
    days_of_pins_left = round(unpublished_pins / 3.0, 1)

    overrides: dict[str, str] = {}
    if AMAZON_LINKS_PATH.exists():
        try:
            raw_ov = json.loads(AMAZON_LINKS_PATH.read_text(encoding="utf-8"))
            if isinstance(raw_ov, dict):
                overrides = {k: str(v).strip() for k, v in raw_ov.items() if not str(k).startswith("_")}
        except Exception:
            pass

    asin_re = re.compile(r"/dp/([A-Z0-9]{10})")
    unique_asins: set[str] = set()
    for url in overrides.values():
        m = asin_re.search(url)
        if m:
            unique_asins.add(m.group(1))

    total_supplies = 0
    direct_linked_supplies = 0
    for gf in guides_files:
        try:
            proj = json.loads(gf.read_text(encoding="utf-8"))
        except Exception:
            continue
        for item in proj.get("supplies", []):
            total_supplies += 1
            query = (item.get("amazon_query") or item.get("name") or "").strip()
            candidate = (item.get("amazon_url") or "").strip()
            if not candidate or "/s?" in candidate or "/s/" in candidate:
                candidate = overrides.get(query, "").strip()
            m = asin_re.search(candidate)
            if m:
                direct_linked_supplies += 1
                unique_asins.add(m.group(1))

    unlinked_supplies = max(0, total_supplies - direct_linked_supplies)
    photos_ready = sum(1 for asin in unique_asins if (SUPPLIES_IMG_DIR / f"{asin}.jpg").exists())
    missing_photos = max(0, len(unique_asins) - photos_ready)

    reasons: list[str] = []
    if unpublished_pins <= 21:
        reasons.append(f"Menos de 1 semana de pins inéditos ({unpublished_pins} restantes ≈ {days_of_pins_left} dias a 3/dia)")
    if reserve_count < 7:
        reasons.append(f"Cofre Reserva com menos de 1 semana ({reserve_count}/7 guias de backup para o ritmo de 1/dia)")
    if unlinked_supplies > 0:
        reasons.append(f"{unlinked_supplies} produto(s) sem link direto /dp/ASIN")
    if missing_photos > 0:
        reasons.append(f"{missing_photos} produto(s) sem foto 512×512 de estúdio")

    return {
        "guides_count": guides_count,
        "reserve_count": reserve_count,
        "total_pins_scheduled": total_pins_scheduled,
        "unpublished_pins": unpublished_pins,
        "days_of_pins_left": days_of_pins_left,
        "total_supplies": total_supplies,
        "direct_linked_supplies": direct_linked_supplies,
        "unlinked_supplies": unlinked_supplies,
        "unique_asins": len(unique_asins),
        "photos_ready": photos_ready,
        "missing_photos": missing_photos,
        "needs_restock": bool(reasons),
        "reasons": reasons,
    }


def days_until_pin_style_review(state: dict, interval_days: int = 30) -> int:
    """Return days remaining until the next 30-day Pin template & analytics review."""
    last_dt = _parse_utc_stamp(state.get("last_pin_style_review_utc", ""))
    if not last_dt:
        return 0
    elapsed_days = (datetime.now(timezone.utc) - last_dt).days
    return max(0, interval_days - elapsed_days)


def _format_pin_review_line(state: dict, interval_days: int = 30) -> str:
    days_left = days_until_pin_style_review(state, interval_days=interval_days)
    if days_left <= 0:
        return "hoje (hora de renovar!)"
    return f"em {days_left} dia(s)"


def check_and_alert_pin_style_review(
    state_path: Path = AUTOPILOT_PATH,
    interval_days: int = 30,
    force: bool = False,
) -> dict:
    """Send a Telegram reminder every interval_days to review Pinterest Analytics & refresh Pin templates."""
    state = load_state(state_path)
    days_left = days_until_pin_style_review(state, interval_days=interval_days)
    if days_left > 0 and not force:
        return {"alerted": False, "days_until_next": days_left}

    token = _get_env("TELEGRAM_BOT_TOKEN")
    chat_id = _get_env("TELEGRAM_CHAT_ID")
    last_txt = state.get("last_pin_style_review_utc") or "nunca revisado"
    msg = (
        "🎨 Hora de revisar o Pinterest e renovar os modelos de Pin!\n\n"
        f"Já se passaram {interval_days} dias desde a última atualização dos templates ({last_txt}).\n\n"
        "O que fazer agora:\n"
        "1. Abra o Pinterest Analytics e veja quais Pins tiveram mais saves e cliques.\n"
        "2. Volte no Antigravity e peça para analisar os formatos em alta no nicho e renovar 1–2 templates de Pin."
    )
    sent = send_reply(token, chat_id, msg)
    if sent:
        state["last_pin_style_review_utc"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        save_state(state, state_path)
    return {"alerted": sent, "days_until_next": interval_days if sent else 0}


def format_inventory_report(
    metrics: dict,
    header: str = "📦 Nook & Clever — Estoque & Abastecimento",
    state: dict | None = None,
) -> str:
    lines = [
        header,
        "",
        f"• Guias publicados no site: {metrics['guides_count']}",
        f"• Guias no Cofre Reserva: {metrics['reserve_count']}",
        f"• Pins inéditos na fila: {metrics['unpublished_pins']}/{metrics['total_pins_scheduled']} (~{metrics['days_of_pins_left']} dias a 3/dia)",
        f"• Produtos com link direto Amazon: {metrics['direct_linked_supplies']}/{metrics['total_supplies']}",
        f"• Fotos de produto (512×512): {metrics['photos_ready']}/{metrics['unique_asins']}",
    ]
    if state is not None:
        lines.append(f"• Próxima revisão de modelos de Pin: {_format_pin_review_line(state)}")
    if metrics["needs_restock"]:
        lines.append("")
        lines.append("Motivos para abastecer:")
        for r in metrics["reasons"]:
            lines.append(f"- {r}")
        lines.append("")
        lines.append("Volte ao Antigravity para abastecer novos produtos/links, fotos 512×512 ou guias reserva.")
    else:
        lines.append("")
        lines.append("Estoque saudável — tudo abastecido para as próximas postagens.")
    return "\n".join(lines)


def _parse_utc_stamp(raw: str) -> datetime | None:
    txt = (raw or "").strip()
    if not txt:
        return None
    for fmt in ("%Y-%m-%d %H:%M UTC", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%SZ"):
        try:
            dt = datetime.strptime(txt, fmt)
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    try:
        dt = datetime.fromisoformat(txt.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def can_send_throttled_alert(
    key: str,
    state_path: Path = AUTOPILOT_PATH,
    cooldown_hours: int = 24,
) -> bool:
    """Return True if at least cooldown_hours have elapsed since state[key]."""
    state = load_state(state_path)
    last_dt = _parse_utc_stamp(state.get(key, ""))
    if not last_dt:
        return True
    return (datetime.now(timezone.utc) - last_dt) >= timedelta(hours=cooldown_hours)


def mark_throttled_alert_sent(
    key: str,
    state_path: Path = AUTOPILOT_PATH,
) -> None:
    """Persist current UTC timestamp under state[key] so alert cooldown survives across runs."""
    state = load_state(state_path)
    state[key] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    save_state(state, state_path)


def check_and_alert_low_inventory(
    state_path: Path = AUTOPILOT_PATH,
    cooldown_hours: int = 24,
    force: bool = False,
) -> dict:
    """Alert Telegram at most once per cooldown_hours when inventory needs restock."""
    metrics = collect_inventory_metrics()
    if not metrics["needs_restock"] and not force:
        return {"alerted": False, "metrics": metrics}

    state = load_state(state_path)
    now = datetime.now(timezone.utc)
    if not force:
        last_dt = _parse_utc_stamp(state.get("last_low_stock_alert_utc", ""))
        if last_dt and (now - last_dt) < timedelta(hours=cooldown_hours):
            return {"alerted": False, "skipped_cooldown": True, "metrics": metrics}

    token = _get_env("TELEGRAM_BOT_TOKEN")
    chat_id = _get_env("TELEGRAM_CHAT_ID")
    header = "⚠️ Estoque baixo — hora de abastecer o Nook & Clever!" if metrics["needs_restock"] else "📦 Nook & Clever — Estoque atual"
    sent = send_reply(token, chat_id, format_inventory_report(metrics, header=header))
    if sent:
        state["last_low_stock_alert_utc"] = now.strftime("%Y-%m-%d %H:%M UTC")
        save_state(state, state_path)
    return {"alerted": sent, "metrics": metrics}


def _format_status(state: dict) -> str:
    metrics = collect_inventory_metrics()
    g_status = "⏸️ PAUSADO" if state.get("paused") else "▶️ ATIVO"
    w_status = "⏸️ PAUSADO" if (state.get("paused") or state.get("pause_weekly")) else "▶️ ATIVO"
    d_status = "⏸️ PAUSADO" if (state.get("paused") or state.get("pause_daily_publish")) else "▶️ ATIVO"
    updated = state.get("updated_at_utc") or "nunca alterado"
    last_cmd = state.get("updated_by_command") or "nenhum"
    return (
        "Nook & Clever — Status do Autopilot\n\n"
        f"• Geral: {g_status}\n"
        f"• Fábrica Semanal (Guias): {w_status}\n"
        f"• Publicador Diário (API): {d_status}\n"
        f"• Guias publicados no site: {metrics['guides_count']}\n"
        f"• Guias no Cofre Reserva: {metrics['reserve_count']}\n"
        f"• Pins inéditos na fila: {metrics['unpublished_pins']}/{metrics['total_pins_scheduled']} (~{metrics['days_of_pins_left']} dias)\n"
        f"• Links diretos Amazon: {metrics['direct_linked_supplies']}/{metrics['total_supplies']}\n"
        f"• Fotos de produto 512×512: {metrics['photos_ready']}/{metrics['unique_asins']}\n"
        f"• Próxima revisão de modelos de Pin: {_format_pin_review_line(state)}\n"
        f"• Último comando: {last_cmd} ({updated})\n\n"
        "Obs.: O RSS Auto-Publish dentro do Pinterest precisa ser pausado lá nas configurações da sua conta Pinterest."
    )


def _help_text() -> str:
    return (
        "Comandos do Nook & Clever Crew:\n\n"
        "/pausar — Pausa fábrica semanal + publicador diário\n"
        "/pausar_semanal — Pausa só a geração semanal de guias\n"
        "/pausar_pins — Pausa só a postagem diária via API\n"
        "/retomar — Reativa todas as automações\n"
        "/status — Mostra estado do autopilot e resumo de estoque\n"
        "/estoque — Ver estoque de pins, reservas, links diretos e fotos de produto\n"
        "/ajuda — Lista estes comandos\n\n"
        "Nota: O comando entra em vigor automaticamente na próxima checagem do GitHub Actions."
    )


def apply_command(cmd: str, state: dict) -> tuple[bool, str | None]:
    """
    Mutates state in-place for a recognized command.
    Returns (changed_pause_flag, reply_message).
    """
    norm = cmd.strip().split()[0].split("@")[0].lower() if cmd.strip() else ""
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    if norm in {"/pausar", "/pause", "/stop"}:
        state["paused"] = True
        state["updated_at_utc"] = now_iso
        state["updated_by_command"] = norm
        return True, (
            "⏸️ Autopilot PAUSADO.\n\n"
            "As automações semanais e diárias vão pular a execução até você enviar /retomar."
        )

    if norm in {"/pausar_semanal", "/pause_weekly"}:
        state["pause_weekly"] = True
        state["updated_at_utc"] = now_iso
        state["updated_by_command"] = norm
        return True, "⏸️ Fábrica Semanal PAUSADA. O publicador diário continua normal."

    if norm in {"/pausar_pins", "/pause_pins"}:
        state["pause_daily_publish"] = True
        state["updated_at_utc"] = now_iso
        state["updated_by_command"] = norm
        return True, "⏸️ Publicador Diário (API) PAUSADO. A fábrica semanal continua normal."

    if norm in {"/retomar", "/resume", "/ativar"}:
        state["paused"] = False
        state["pause_weekly"] = False
        state["pause_daily_publish"] = False
        state["updated_at_utc"] = now_iso
        state["updated_by_command"] = norm
        return True, "▶️ Autopilot RETOMADO! Todos os agendamentos voltaram ao normal."

    if norm in {"/status"}:
        return False, _format_status(state)

    if norm in {"/estoque", "/inventory", "/stock"}:
        return False, format_inventory_report(collect_inventory_metrics(), state=state)

    if norm in {"/ajuda", "/help", "/start"}:
        return False, _help_text()

    return False, None


def sync_telegram_commands(state_path: Path = AUTOPILOT_PATH) -> tuple[dict, list[str]]:
    """
    Poll Telegram getUpdates for new commands from the authorized chat_id,
    apply them in order, save state if changed, and reply to each recognized command.
    """
    state = load_state(state_path)
    token = _get_env("TELEGRAM_BOT_TOKEN")
    chat_id = _get_env("TELEGRAM_CHAT_ID")
    applied: list[str] = []

    if not token or not chat_id:
        print("[TelegramControl] TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID not configured; using local state.")
        return state, applied

    offset = int(state.get("last_update_id") or 0) + 1
    query = urllib.parse.urlencode({"offset": offset, "timeout": 0, "limit": 50})
    resp = _tg_call(token, f"getUpdates?{query}")
    if not resp or not resp.get("ok"):
        return state, applied

    updates = resp.get("result") or []
    max_uid = int(state.get("last_update_id") or 0)
    last_reply: str | None = None

    for upd in sorted(updates, key=lambda u: u.get("update_id", 0)):
        uid = int(upd.get("update_id", 0))
        if uid > max_uid:
            max_uid = uid

        msg = upd.get("message") or upd.get("edited_message") or {}
        sender_chat_id = str((msg.get("chat") or {}).get("id", ""))
        text = (msg.get("text") or "").strip()

        if sender_chat_id != str(chat_id) or not text.startswith("/"):
            continue

        _, reply = apply_command(text, state)
        if reply:
            applied.append(text.split()[0].lower())
            last_reply = reply

    state_changed = max_uid > int(state.get("last_update_id") or 0) or bool(applied)
    if state_changed:
        state["last_update_id"] = max_uid
        save_state(state, state_path)

    if last_reply:
        send_reply(token, chat_id, last_reply)

    return state, applied


def is_gate_open(gate: str, state: dict) -> bool:
    if state.get("paused"):
        return False
    if gate == "weekly" and state.get("pause_weekly"):
        return False
    if gate == "daily" and state.get("pause_daily_publish"):
        return False
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description="Telegram remote pause/resume gate for Nook & Clever")
    parser.add_argument("--sync", action="store_true", help="Only sync Telegram commands and reply")
    parser.add_argument(
        "--gate",
        choices=["weekly", "daily"],
        help="Evaluate whether the given workflow should run and write GITHUB_OUTPUT",
    )
    parser.add_argument(
        "--check-inventory",
        action="store_true",
        help="Check pin/product/photo inventory and send low-stock Telegram alert (with 24h cooldown)",
    )
    args = parser.parse_args()

    state, applied = sync_telegram_commands()
    print(f"[TelegramControl] Commands applied: {applied or 'none'} | State: paused={state['paused']}, weekly={state['pause_weekly']}, daily={state['pause_daily_publish']}")

    if args.check_inventory:
        inv_res = check_and_alert_low_inventory()
        print(f"[TelegramControl] Inventory check: {inv_res}")

    should_run = True
    if args.gate:
        should_run = is_gate_open(args.gate, state)
        if not should_run:
            print(f"[TelegramControl] Gate '{args.gate}' is PAUSED. Skipping workflow execution.")
        else:
            print(f"[TelegramControl] Gate '{args.gate}' is OPEN. Proceeding.")

    gh_output = os.environ.get("GITHUB_OUTPUT", "").strip()
    if gh_output:
        with open(gh_output, "a", encoding="utf-8") as fh:
            fh.write(f"should_run={'true' if should_run else 'false'}\n")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
