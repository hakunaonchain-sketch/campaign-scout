# Campaign Scout

A daily Telegram report of **new clipping campaigns in Hakuna's niche**: finance, crypto, trading, business, wealth creation, entrepreneurship, investing and AI/tech business. It runs free on GitHub Actions every day at **7:30 AM WAT** (06:30 UTC) and sends the report through @Cliponly_bot, the same bot and chat as Podcast Scout.

## How it works
1. Reads the public Content Rewards campaign sitemap (`contentrewards.com/sitemap-campaigns.xml`, about 790 campaigns) and each public campaign page. The page carries the campaign data as JSON: status, pay per 1K, min/max payout per platform, budget and spend, clipper count, approved posts, daily views, geo-priced rate tiers and any public guidelines. No login or cookies.
2. Keeps clipping (or reposting) campaigns paid per 1,000 views that match the niche (category + topic keywords).
3. Adds details Content Rewards hides until you join, from ClippingAlpha's public campaign pages: audience/geo rules (e.g. "At least 50% of viewers in US, Canada, UK, France and Australia"), the "stalled" label and brief rules. ClippingAlpha pages link to the original Content Rewards campaign through `/go/<id>`, which gives an exact match. The slug-to-campaign map is cached in `ca_map.json`; only new slugs are looked up each day.
4. Drops campaigns that are paused, stalled, nearly out of budget (under $25 or under 2% left), limited to clippers based in another country, or that pay $0 for views from Nigeria.
5. Scores each one out of 100: pay per 1K (25), budget left (20), competition by clipper count (15), niche fit (20), geo/audience restrictions (10), payout reliability (10).
6. Compares with `seen.json`. Only campaigns never seen before are sent. If nothing is new it sends "No new niche campaigns today", so you know it ran. The workflow commits `seen.json` and `ca_map.json` back to the repo.

On the very first run it sends a one-time list of everything currently live in the niche, then marks every known campaign as seen.

## Run it now
Actions tab, **daily-campaigns**, **Run workflow**. `dry_run` prints the message in the log without sending it. `include_seen` also lists live niche campaigns already sent.

## Secrets
`TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` (same values as podcast-scout).
