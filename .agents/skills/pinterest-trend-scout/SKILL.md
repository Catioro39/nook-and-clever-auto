---
name: pinterest-trend-scout
description: >-
  Researches live US Pinterest, Reddit, and editorial home/DIY trends, adapts the highest-converting
  ideas to the Nook & Clever brand (small-space DIY, renter-friendly makeovers, under-$50 organization),
  creates new project JSON guides, rebuilds the Netlify static site, and generates varied multi-template
  Pinterest pins + a safe anti-ban scheduling CSV. Activate when the user asks to research Pinterest
  trends, run the weekly content pipeline, or add new trending DIY posts/pins.
---

# Nook & Clever — Pinterest Trend Scout & Content Agent

Follow this exact procedure whenever the user asks to scout new Pinterest trends or produce the weekly content batch:

## Step 1: Collect Live Trend Signals
1. Run the automated scout script first:
   ```powershell
   python scripts/trend_scout.py
   ```
2. Read `docs/WEEKLY_BRIEF.md` and `data/weekly_trend_brief.json`.
3. Supplement with 2–3 targeted `search_web` queries for **Pinterest Trends US** in our niche (e.g., `"Pinterest Trends" DIY home organization renter friendly <current month/season>` and `"Pinterest" trending small space decor makeover`) to capture fresh search surges not yet on RSS.

## Step 2: Adapt & Select 2–3 High-Conversion Winners
Filter every candidate through the **Nook & Clever Conversion Filter**:
- **US Market Fit:** English (`en-US`), USD prices under `$50`, US dimensions (`inches`/`ft`).
- **Clear Amazon Monetization:** Can we naturally recommend 3–5 specific Amazon items (organizers, peel-and-stick, hardware, lighting, paint tools, baskets)?
- **Renter / Small-Space Angle:** Always adapt broad home trends into a **weekend-achievable, deposit-safe, small-apartment** project.
- **Anti-Duplicate:** Cross-check `content/projects/*.json` so we never repeat an existing slug or core angle.
- **Board Balance:** Prefer boards in `config/boards.json` that currently have the fewest guides.

Present the top 3 adapted proposals to the user (or proceed directly if they asked for full execution).

## Step 3: Produce Editorial-Grade Project Files & Unique Photos
For each approved idea:
1. Generate a cohesive, sunlit, 35mm DSLR editorial photo (`2:3` vertical) via the `image-generator` subagent (zero text/watermarks, warm lived-in US apartment style matching `assets/photos/`) and save it into `assets/photos/<slug>-hero.jpg`.
2. Create `content/projects/<slug>.json` following the exact schema of existing files in `content/projects/`:
   - Concrete specs (`budget`, `time`, `difficulty`, `renter_friendly`, `space_needed`)
   - Practical intro + `why_it_works` (zero AI clichés)
   - 4 specific `supplies` with realistic USD prices and `amazon_query` (plus `amazon_url` if the user gave SiteStripe links)
   - 5–6 actionable steps with exact inches/ratios
   - 3 honest `mistakes_to_avoid` and 2 `faqs`
   - **3 distinct `pin_variants`** rotating across different templates (`editorial_band`, `split_collage`, `magazine_cover`, `checklist_teaser`, `bold_lower_third`) with click-driving hooks (budget, time, list count, or supply-list tease).

## Step 4: Rebuild Site & Render Fresh Varied Pins
1. Rebuild the Netlify static site:
   ```powershell
   python scripts/build_site.py
   ```
2. Render the new pins and refresh the safe spaced schedule:
   ```powershell
   python scripts/generate_pins.py
   ```
   *(Optional: pass `--tall` if the user prefers 1080×1920 instead of 1000×1500.)*
3. Visually inspect at least 1 generated PNG pin via `read_file` to verify zero text overflow or awkward cropping.
4. Report the new articles, new pins, target boards, and remind the user to paste any direct Amazon SiteStripe URLs before deploying `dist/` to Netlify.
