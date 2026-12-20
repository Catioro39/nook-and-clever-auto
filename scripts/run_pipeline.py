"""
Nook & Clever — Master Multi-Agent Pipeline Orchestrator
Coordinates all 5 specialized agents in sequence for maximum visual retention & site conversion:
  1. Agent 1 (Trend & Viral Niche Scout)     -> Live trends + Evergreen niche winners
  2. Agent 2 (Remodel & Conversion Architect)-> Original under-$50 renter blueprints + Amazon kits
  3. Agent 3 (Visual Retention & Hook Dir.)  -> CTR hook audit + 5-template Pin Studio render
  4. Agent 4 (Site & Conversion Builder)     -> Netlify static build + pins-rss.xml + compliance audit
  5. Agent 5 (Safe Pinterest Publisher)      -> Anti-ban cooldowns + CSV / RSS / Official API v5

Outputs executive system health report -> docs/SYSTEM_STATUS.md
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agents import (
    cloud_producer_agent,
    publisher_agent,
    qa_verifier_agent,
    remodel_architect_agent,
    site_conversion_agent,
    trend_scout_agent,
    visual_director_agent,
)
from agents.telegram_control import (
    check_and_alert_low_inventory,
    check_and_alert_pin_style_review,
)
from agents.telegram_notifier import send_telegram

DOCS_DIR = ROOT / "docs"


def write_system_status(r1: dict, r2: dict, r_qa: dict, r3: dict, r4: dict, r5: dict) -> Path:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    tpl_summary = ", ".join(f"`{k}`: {v}" for k, v in sorted(r3["template_distribution"].items()))
    lines = [
        "# Nook & Clever — Multi-Agent Growth System Status",
        "",
        f"**Last Full Crew Run:** {now}  ",
        f"**Live Website:** {r4['site_url']}  ",
        f"**Pinterest Auto-Publish Pin RSS:** {r4['pins_rss_url']}  ",
        "",
        "---",
        "",
        "## Pipeline Scorecard",
        "",
        "| Agent | Role | Status | Key Output |",
        "| :--- | :--- | :--- | :--- |",
        f"| **Agent 1** | Trend & Viral Niche Scout | OK | {r1['total_live_signals']} live signals + {len(r1['top_evergreen_winners'])} evergreen winners (`01_trend_queue.json`) |",
        f"| **Agent 2** | Remodel & Conversion Architect | OK | {r2['briefs_count']} remodeled under-$50 blueprints (`02_remodel_briefs.json`) |",
        f"| **Agent QA** | Editorial Sense & Vision Verifier | {'PASS' if r_qa['quarantined'] == 0 else 'QUARANTINED'} | {r_qa['approved']}/{r_qa['total_checked']} approved, {r_qa['auto_healed_photos']} photo fixes, {r_qa['quarantined']} blocked (`02c_qa_verification.json`) |",
        f"| **Agent 3** | Visual Retention & Hook Director | OK | {r3['total_pins_audited']} pins audited — Avg CTR Score **{r3['avg_retention_ctr_score']}/100** (`03_visual_audit.json`) |",
        f"| **Agent 4** | Site & Conversion Builder | {'PASS' if r4['all_conversion_checks_passed'] else 'WARN'} | {r4['projects_built']} guides + `pins-rss.xml` + FTC/RichPin/HowTo checks (`04_site_audit.json`) |",
        f"| **Agent 5** | Safe Pinterest Publisher | OK | {len(r5['next_safe_batch_today'])}/{r5['anti_ban_guardrails']['daily_hard_cap']} safe pins queued today (`05_publish_queue.json`) |",
        "",
        "## Visual Variety Distribution (Anti-Spam Guarantee)",
        f"- **Templates Active:** {tpl_summary}",
        f"- **Pins Mirrored to Live CDN (`dist/pins/`):** {r3['mirrored_to_dist_pins']} PNG files",
        "",
        "## Next 4 Remodeled Opportunities Ready to Produce",
        "",
    ]
    for b in r2["remodel_briefs"]:
        tag = "LIVE TREND" if b["signal_type"] == "live_trend" else "EVERGREEN WINNER"
        lines.append(f"1. **[{tag} • {b['conversion_score']}/100] {b['remodeled_title']}**")
        lines.append(f"   - Board: `{b['target_board_name']}` | Budget: `{b['budget_cap']}` | Templates: `{', '.join(v['template'] for v in b['pin_strategy_variants'])}`")

    lines.extend(
        [
            "",
            "## Safe Publishing Queue (Next Batch Today — Max 3 Fresh Pins/Day)",
            "",
        ]
    )
    for row in r5["next_safe_batch_today"]:
        lines.append(
            f"- **{row['scheduled_time_est']} EST** → `{row['board_name']}` | `{row['template']}` | [{row['pin_title']}]({row['destination_url']})"
        )

    out_path = DOCS_DIR / "SYSTEM_STATUS.md"
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Nook & Clever 5-Agent Growth Crew")
    parser.add_argument("--skip-render", action="store_true", help="Skip re-rendering PNGs (audit existing pins only).")
    parser.add_argument("--tall", action="store_true", help="Render pins at 1080x1920 instead of 1000x1500.")
    parser.add_argument("--produce-cloud", type=int, default=0, help="Generate N new guides via Gemini API before rendering.")
    parser.add_argument("--publish-api", action="store_true", help="Publish today's safe batch via official Pinterest API v5.")
    parser.add_argument("--max-pins", type=int, default=3, help="Daily safe pin limit (default 3, max 5).")
    parser.add_argument("--notify-telegram", action="store_true", help="Send final executive summary to Telegram Bot.")
    args = parser.parse_args()

    print("=== NOOK & CLEVER 5-AGENT GROWTH CREW ===")
    try:
        r1 = trend_scout_agent.run()
        r2 = remodel_architect_agent.run()
        cloud_report = None
        new_slugs = None
        if args.produce_cloud > 0:
            cloud_report = cloud_producer_agent.run(count=args.produce_cloud)
            # Only run Vision QA on newly generated cloud guides (reserve vault guides are already vetted)
            new_slugs = [
                p["slug"]
                for p in cloud_report.get("produced", [])
                if not p.get("promoted_from_reserve")
            ]
        # Verify newly generated guides with Multimodal Vision (or all guides deterministically if no new cloud guides)
        r_qa = qa_verifier_agent.run(only_slugs=new_slugs or None, enable_vision=bool(new_slugs))
        # If QA quarantined any newly generated guide, automatically promote from Reserve Vault so the week never goes empty
        if args.produce_cloud > 0 and r_qa.get("quarantined", 0) > 0:
            promoted_after_qa = cloud_producer_agent.promote_from_reserve(needed=r_qa["quarantined"])
            if promoted_after_qa and cloud_report is not None:
                cloud_report["produced"].extend(promoted_after_qa)
                cloud_report["produced_count"] = len(cloud_report["produced"])
                cloud_report["promoted_from_reserve_count"] = cloud_report.get("promoted_from_reserve_count", 0) + len(promoted_after_qa)
                cloud_report["reserve_remaining_count"] = cloud_producer_agent.count_reserve_guides()
        r3 = visual_director_agent.run(render=not args.skip_render, tall=args.tall)
        r4 = site_conversion_agent.run()
        r5 = publisher_agent.run(
            mode="api-publish" if args.publish_api else "plan",
            max_pins=args.max_pins,
        )
        status_path = write_system_status(r1, r2, r_qa, r3, r4, r5)
        print(f"=== CREW COMPLETE | Dashboard: {status_path} ===")

        if args.notify_telegram:
            new_cnt = cloud_report["produced_count"] if cloud_report else 0
            res_left = cloud_producer_agent.count_reserve_guides()
            pub_cnt = sum(1 for x in r5.get("api_publish_results", []) if x.get("status") == "published")
            send_telegram(
                f"Pipeline concluído!\n"
                f"• Novos guias entregues: `{new_cnt}` (Reservas no cofre: `{res_left}`)\n"
                f"• Agente Verificador QA: `{r_qa['approved']}/{r_qa['total_checked']}` aprovados | Fotos corrigidas: `{r_qa['auto_healed_photos']}` | Bloqueados: `{r_qa['quarantined']}`\n"
                f"• Guias no site: `{r4['projects_built']}` (Checks: `{'PASS' if r4['all_conversion_checks_passed'] else 'WARN'}`)\n"
                f"• Pins auditados: `{r3['total_pins_audited']}` (CTR médio: `{r3['avg_retention_ctr_score']}/100`)\n"
                f"• Publicados via API agora: `{pub_cnt}`\n"
                f"• Site: {r4['site_url']}",
                level="SUCCESS",
            )
            try:
                check_and_alert_low_inventory()
            except Exception as exc:
                print(f"[Pipeline] Low-inventory check warning: {exc}")
            try:
                check_and_alert_pin_style_review()
            except Exception as exc:
                print(f"[Pipeline] Pin style review reminder warning: {exc}")
    except Exception as exc:
        send_telegram(f"Erro crítico no pipeline Nook & Clever:\n`{exc}`", level="ERROR")
        raise


if __name__ == "__main__":
    main()
