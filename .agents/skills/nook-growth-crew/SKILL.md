---
name: nook-growth-crew
description: >-
  Orchestrates the 5-agent Nook & Clever Pinterest Growth & Conversion Crew:
  (1) Trend & Viral Niche Scout (live rising trends + evergreen US niche winners),
  (2) Remodel & Conversion Architect (original under-$50 renter blueprints + Amazon kits),
  (3) Visual Retention & Hook Director (CTR audit + 5-template editorial Pin Studio),
  (4) Site & Conversion Builder (Netlify static site + pins-rss.xml + FTC/Rich Pin audit),
  (5) Safe Pinterest Publisher (anti-ban cooldowns + CSV / RSS / official API v5).
  Activate when the user asks to run the multi-agent system, scout trending or evergreen
  Pinterest ideas, remodel top niche posts for higher conversion, or update & deploy the site.
---

# Nook & Clever — 5-Agent Growth & Conversion Crew

When the user asks to run the multi-agent system or produce a new weekly wave of high-converting content:

## Phase 1: Run the Automated 5-Agent Intelligence & Audit Pipeline
```powershell
python scripts/run_pipeline.py --skip-render
```
Read:
- `docs/SYSTEM_STATUS.md` (overall crew scorecard)
- `data/pipeline/01_trend_queue.json` (live rising trends + evergreen US niche winners)
- `data/pipeline/02_remodel_briefs.json` (remodeled under-$50 conversion blueprints)
- `data/pipeline/03_visual_audit.json` (pin CTR scores & weak-hook alerts)

Optionally run 2 targeted `search_web` checks for **Pinterest Trends US** in our weakest-covered boards to catch breaking micro-trends.

## Phase 2: Remodel & Produce New Editorial Guides (Human-Approved or Autonomous)
For the top 2–3 briefs in `02_remodel_briefs.json`:
1. Generate a unique vertical 2:3 daylight editorial photo (`assets/photos/<slug>-hero.jpg`) via `image-generator` matching Nook & Clever's warm magazine aesthetic.
2. Create an ORIGINAL `content/projects/<slug>.json` (never copy external articles) containing:
   - Concrete US dimensions (`inches`/`ft`), under-`$50` budget, explicit renter-safety note
   - 4 high-intent Amazon supplies with realistic USD prices + `amazon_query` / `amazon_url`
   - 5–6 actionable steps, 3 honest `mistakes_to_avoid`, 2 `faqs`
   - 3 distinct `pin_variants` rotating across our 5 templates (`editorial_band`, `split_collage`, `magazine_cover`, `checklist_teaser`, `bold_lower_third`) targeting **90+/100 CTR Score** (price/number anchor + renter/time hook + mobile-short headline).

## Phase 3: Full Render, Conversion Audit & Deploy
1. Run the full 5-agent crew with fresh pin rendering:
   ```powershell
   python scripts/run_pipeline.py
   ```
2. Visually inspect at least 1 newly rendered PNG in `output/pins/` via `read_file`.
3. Verify `data/pipeline/04_site_audit.json` reports `"all_conversion_checks_passed": true`.
4. Deploy updated `dist/` (including `dist/pins-rss.xml` and `dist/pins/`) to Netlify via the Netlify plugin, and report the new guides, CTR scores, and safe daily posting batch!
