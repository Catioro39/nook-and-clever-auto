---
trigger: always_on
---

# Nook & Clever — Project & Brand Rules

When creating or updating articles, pins, copy, or templates in this workspace:

1. **Market & Language:** All user-facing blog content, pin titles, pin descriptions, alt text, and SEO metadata MUST be written in natural **American English (`en-US`)** with USD prices (`$`) and US imperial measurements (`inches`, `ft`). Explanations to the project owner in chat remain in Portuguese unless asked otherwise.
2. **Anti-AI-Slop Editorial Standard:**
   - Never use clichés like "In today's fast-paced world", "elevate your space", "game-changer", "dive in", or "transform your home effortlessly".
   - Every DIY guide must include concrete dimensions, realistic dollar budgets, realistic time estimates, explicit renter-safety notes, and honest trade-offs/mistakes to avoid.
3. **Conversion & Compliance:**
   - Every project page must display an Amazon Associates affiliate disclosure near the top.
   - Every project must have a structured `supplies` list with specific product names, approximate USD prices, and affiliate links (`amazon_url` or search URL with the configured `amazon_associates_tag`).
4. **Pinterest Visual Variety & Anti-Ban Safety:**
   - Never generate identical pins for the same URL. Each article should rotate across distinct templates (`editorial_band`, `split_collage`, `magazine_cover`, `checklist_teaser`, `bold_lower_third`).
   - Keep recommended posting cadence at **3–5 fresh pins/day** max, spaced at least **7 days** apart for the same destination URL.
   - Always include click-driving curiosity/value hooks on pins (budget, number of hacks, time, or "Full Supply List & Tutorial") rather than plain unlabeled aesthetic photos.
5. **Product-First Workflow, Real Price Verification & Image Compliance for New Guides:**
   - **Check Real US Amazon Prices First:** Before deciding or promising a guide's budget cap/title (such as `"Under $50"`), verify the live, in-stock US Amazon USD price of the 2–4 core products so the advertised budget matches the real Core Kit sum. Never guess or hardcode outdated low prices.
   - **Verified `/dp/<ASIN>` Links Before Image Generation:** First select 2–4 real, in-stock US Amazon products with verified `/dp/<ASIN>` URLs (stored in `config/amazon_links.json` or `amazon_url`), then prompt Nano Banana to stage the editorial interior photograph faithfully depicting those exact products (matching color, material, and form factor) so clicks land on the exact pictured item.
   - **Amazon Associates Image Compliance (Anti-Ban):** NEVER scrape, download, save, or hotlink product images directly from Amazon product pages. Under the Amazon Associates Operating Agreement, official Amazon product photos may only be pulled automatically via the sanctioned **PA-API 5.0 / Creators API** (which unlocks after 3 qualifying sales within 180 days). Until PA-API credentials are active, use the Amazon listing strictly as a temporary visual reference to generate uniform `1:1` (`512×512`) Nano Banana studio product thumbnails on `#F8F6F1` saved at `assets/images/supplies/<ASIN>.jpg` (with automatic SVG fallback `assets/icons/supplies/*.svg`).
