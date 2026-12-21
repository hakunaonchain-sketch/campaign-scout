#!/usr/bin/env python3
"""Campaign Scout: every morning, find NEW clipping campaigns in Hakuna's niche
(finance, crypto, trading, business, wealth, entrepreneurship, investing, AI/tech business)
that a Nigeria-based clipper can get paid for, and send them to Telegram via @Cliponly_bot.

Sources (public, no login, no cookies):
  * Content Rewards sitemap + campaign pages (embedded JSON: status, rates, min/max payout,
    budget, spend, creators, approvals, daily views, geo rate tiers, public guidelines).
  * ClippingAlpha public pages (enrichment only): audience/geo rules, stalled labels, brief rules.
State: seen.json (committed back to the repo by the workflow).
"""
import datetime as dt
import html
import json
import math
import os
import re
import sys
import time
import urllib.error
import urllib.request

import ca
import cr
from niche import niche_fit

HERE = os.path.dirname(os.path.abspath(__file__))
SEEN_PATH = os.path.join(HERE, "seen.json")
MAP_PATH = os.path.join(HERE, "ca_map.json")
OUT_DIR = os.path.join(HERE, "work")
WAT = dt.timezone(dt.timedelta(hours=1))

DRY_RUN = os.environ.get("DRY_RUN") == "1"
INCLUDE_SEEN = os.environ.get("INCLUDE_SEEN") == "1"   # manual run: also list live niche campaigns already sent

MIN_BUDGET_LEFT = 25.0      # USD; below this a campaign is treated as out of budget
NEW_GRACE_DAYS = 7          # campaigns younger than this are never called stalled for having no activity
QUIET_DAYS = 14             # no views in this many days (and older than that) = stalled
CREATOR_COUNTRY_BLOCK = re.compile(
    r"(?:clippers?|creators?)\s+(?:must\s+be\s+|need\s+to\s+be\s+)?(?:based|located|residing)\s+in\s+(?:the\s+)?([A-Z][A-Za-z ]{2,30})"
    r"|only\s+for\s+(?:clippers?|creators?)\s+(?:based\s+)?in\s+(?:the\s+)?([A-Z][A-Za-z ]{2,30})")
NIGERIA_WORDS = re.compile(r"nigeria|africa|worldwide|anywhere|global", re.I)

PLAT = {"tiktok": "TikTok", "instagram": "Instagram", "youtube": "YouTube", "x": "X", "facebook": "Facebook",
        "threads": "Threads", "snapchat": "Snapchat"}
COUNTRY = {"US": "US", "CA": "Canada", "GB": "UK", "UK": "UK", "AU": "Australia", "FR": "France", "DE": "Germany",
           "NZ": "New Zealand", "IE": "Ireland", "NG": "Nigeria", "IN": "India", "PK": "Pakistan", "BD": "Bangladesh"}


def log(*a):
    print(*a, flush=True)


def parse_dt(s):
    if not s:
        return None
    try:
        return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    except Exception:
        return None


def money(x):
    if x is None:
        return "unknown"
    return f"${x:,.0f}" if abs(x - round(x)) < 0.005 else f"${x:,.2f}"


def rate_str(cents):
    if cents is None:
        return "unknown"
    s = f"${cents / 100:.2f}"
    return s.rstrip("0").rstrip(".")


# ------------------------------------------------------------------ extraction
def geo_from_rates(cfg):
    """Geo-priced payouts: what a view from Nigeria (NG) earns."""
    g = cfg.get("geoRates")
    if not g:
        return None
    ng_rates, tiers_txt = [], []
    ng_in_tier = False
    for t in g.get("tiers") or []:
        cs = [c.upper() for c in t.get("countries") or []]
        if "NG" in cs:
            ng_in_tier = True
            ng_rates.append(t.get("rate") or 0)
        tiers_txt.append(f"{t.get('label') or '/'.join(cs)} ({', '.join(COUNTRY.get(c, c) for c in cs)}): {rate_str(t.get('rate'))}/1K")
    row = [r.get("rate") or 0 for r in g.get("restOfWorld") or []]
    if row:
        tiers_txt.append(f"rest of world: {rate_str(max(row))}/1K")
    ng = (max(ng_rates) if ng_rates else 0) if ng_in_tier else (max(row) if row else None)
    seen, uniq = set(), []
    for t in tiers_txt:
        k = re.sub(r": \$[\d.]+, ", "", t)
        if k not in seen:
            seen.add(k)
            uniq.append(t)
    return {"ng_rate_cents": ng, "tiers": uniq}


def desc_geo(text):
    """Audience rules written in the public description/guidelines."""
    out = []
    for m in re.finditer(r"[^.\n]*\b(?:audience|viewers)\b[^.\n]*", text or "", re.I):
        s = m.group(0).strip()
        if re.search(r"\b(US|U\.S\.|USA|UK|United States|Canada|Australia|Tier[- ]?1|countr|Pakistan|India|France|German|Europe|Nigeria|Brazil)", s) \
                and re.search(r"%|only|tier|must|count|from|based", s, re.I) and len(s) < 220:
            if s not in out:
                out.append(s)
    return out[:3]


def tier_geo(text):
    out = []
    for m in re.finditer(r"[^\n.]*\bTier[- ]?(?:1|one)\b[^\n.]*", text or "", re.I):
        s = m.group(0).strip()
        if len(s) < 220 and s not in out:
            out.append(s)
    return out[:2]


def build_records(data, now):
    recs = []
    for cid, v in data.items():
        d, card = v["detail"], v.get("card") or {}
        cfg = d.get("configuration") or {}
        content = cfg.get("content") or {}
        m = (card.get("metrics") or d.get("metrics") or {})
        budget = (cfg.get("budget") or 0) / 100
        spent = (m.get("budgetSpentCents") or 0) / 100
        raw_pm = cfg.get("payoutModel")
        pm = [p for p in (raw_pm if isinstance(raw_pm, list) else []) if isinstance(p, dict) and p.get("platform")]
        cp = m.get("chartPoints") or []
        launch = parse_dt(d.get("launchDate")) or parse_dt(d.get("createdAt"))
        g = content.get("guidelines")
        recs.append({
            "id": cid,
            "url": cr.PAGE.format(cid),
            "name": (d.get("name") or "").strip(),
            "org": ((d.get("organization") or {}).get("name") or "").strip(),
            "verified": bool((d.get("organization") or {}).get("verified")),
            "desc": d.get("description") or "",
            "guidelines": g if isinstance(g, str) and not g.startswith("$") else "",
            "status": d.get("status"),
            "type": d.get("type"),
            "cats": [x["id"] for x in content.get("contentCategories") or []],
            "types": [x["id"] for x in content.get("contentTypes") or []],
            "requires_application": bool(d.get("requiresApplication")),
            "end": parse_dt(d.get("endDate")),
            "launch": launch,
            "age_days": (now - launch).total_seconds() / 86400 if launch else None,
            "budget": budget,
            "spent": spent,
            "left": max(budget - spent, 0.0),
            "payouts": pm,
            "creators": m.get("creatorCount"),
            "approved": m.get("approvedSubmissionCount"),
            "views": m.get("totalViews"),
            "views_recent": sum(p.get("totalViews") or 0 for p in cp[-QUIET_DAYS:]) if cp else None,
            "geo_rates": geo_from_rates(cfg),
        })
    return recs


# ------------------------------------------------------------------ filters
def clipping_ok(r):
    if r["type"] != "cpm":
        return False
    t = set(r["types"])
    if not t:
        return True   # older campaigns have no type listed
    return bool(t & {"clipping", "reposting"})


def evaluate(r, cai):
    """Return (keep, reasons)."""
    reasons = []
    if r["status"] != "active":
        reasons.append(f"status {r['status']}")
    if r["end"] and r["end"] < dt.datetime.now(dt.timezone.utc):
        reasons.append("ended")
    if not clipping_ok(r):
        reasons.append("not a clipping campaign")
    fit, why = niche_fit(r["name"], r["desc"] + " " + (r["guidelines"] or ""), r["org"], r["cats"])
    r["fit"], r["fit_why"] = fit, why
    if not fit:
        reasons.append("off-niche")
    if r["budget"] > 0 and (r["left"] < MIN_BUDGET_LEFT or r["left"] / r["budget"] < 0.02):
        reasons.append(f"budget nearly used up ({money(r['left'])} left)")
    age = r["age_days"] or 0
    if cai and (cai.get("paused") or (cai.get("state") or "").lower() == "paused"):
        reasons.append("paused")
    if cai and cai.get("stalled"):
        reasons.append("stalled (ClippingAlpha: no spend or approvals in 3 days)")
    elif not cai and age > NEW_GRACE_DAYS and not (r["approved"] or 0) and not (r["views"] or 0):
        reasons.append("stalled (no approved clips yet)")
    elif age > QUIET_DAYS and r["views_recent"] == 0:
        reasons.append(f"stalled (no views in {QUIET_DAYS} days)")
    text = " ".join([r["desc"], r["guidelines"] or "", " ".join((cai or {}).get("rules") or [])])
    m = CREATOR_COUNTRY_BLOCK.search(text)
    if m:
        where = (m.group(1) or m.group(2) or "").strip()
        if where and not NIGERIA_WORDS.search(where):
            reasons.append(f"only for clippers based in {where}")
    gr = r["geo_rates"]
    if gr and gr["ng_rate_cents"] == 0:
        reasons.append("views from Nigeria earn $0 (geo-priced rates)")
    return (not reasons), reasons


# ------------------------------------------------------------------ geo
def geo_summary(r, cai):
    parts = []
    if cai and cai.get("geo"):
        parts.extend(g.split(" | ")[0].strip() for g in cai["geo"])
    for s in desc_geo(r["desc"] + "\n" + (r["guidelines"] or "")) + tier_geo(r["desc"] + "\n" + (r["guidelines"] or "")):
        if not any(s.lower() in p.lower() or p.lower() in s.lower() for p in parts):
            parts.append(s)
    gr = r["geo_rates"]
    if gr:
        parts.append("pay depends on viewer country: " + "; ".join(gr["tiers"]))
    if parts:
        return " | ".join(parts), True
    if cai:
        return "none listed", True
    return "unknown (brief hidden until you join)", False


def geo_penalty(geo_text, known):
    t = geo_text.lower()
    if not known:
        return 5
    if t.startswith("none listed"):
        return 10
    tier1 = bool(re.search(r"\b(uk|united kingdom|australia|france|europe|germany)\b", t))
    us_ca_only = bool(re.search(r"\b(us|usa|united states)\b", t)) and not tier1 and not re.search(r"nigeria|africa", t)
    if re.search(r"views count from", t):
        return 5 if tier1 else (1 if us_ca_only else 3)
    if us_ca_only:
        return 3
    if tier1:
        return 7
    return 5


# ------------------------------------------------------------------ score
def score(r, geo_text, geo_known):
    plats = [p for p in r["payouts"] if p.get("rate")]
    pref = [p for p in plats if p["platform"] in ("x", "tiktok", "youtube")] or plats
    best = max((p["rate"] for p in pref), default=0)
    pay = 25 * min(best / 300, 1.0)
    left = r["left"]
    bud = 20 * min(max(math.log10(max(left, 1) / 50) / math.log10(5000 / 50), 0), 1) if left > 50 else 0
    c = r["creators"]
    if c is None:
        comp = 7
    else:
        comp = 15 if c <= 5 else 13 if c <= 20 else 10 if c <= 50 else 7 if c <= 150 else 4 if c <= 400 else 1
    fit = {"strong": 20, "good": 15, "partial": 8}.get(r["fit"], 0)
    if "non-English" in (r["fit_why"] or ""):
        fit = max(fit - 4, 0)
    geo = geo_penalty(geo_text, geo_known)
    # Content Rewards / Whop payouts are established; a verified organizer and a record of approvals add confidence.
    rel = 6 + (2 if r["verified"] else 0) + (2 if (r["approved"] or 0) > 0 else 0)
    total = pay + bud + comp + fit + geo + rel
    r["score_parts"] = dict(pay=round(pay, 1), budget=round(bud, 1), competition=comp, niche=fit, geo=geo, reliability=rel)
    return int(round(min(total, 100)))


# ------------------------------------------------------------------ formatting
def pay_lines(r):
    by = {}
    for p in r["payouts"]:
        by.setdefault(p["platform"], p)
    order = ["tiktok", "instagram", "youtube", "x", "facebook"]
    plats = sorted(by, key=lambda k: order.index(k) if k in order else 9)
    rates = sorted({p.get("rate") for p in by.values() if p.get("rate") is not None})
    if not rates:
        pay = "unknown"
    elif len(rates) == 1:
        pay = f"{rate_str(rates[0])} per 1K views"
    else:
        pay = ", ".join(f"{PLAT.get(k, k)} {rate_str(by[k].get('rate'))}" for k in plats) + " per 1K views"

    def rng(xs):
        if not xs:
            return "unknown"
        return money(xs[0] / 100) if len(xs) == 1 else f"{money(xs[0] / 100)}-{money(xs[-1] / 100)}"
    mins = sorted({p.get("minPayout") for p in by.values() if p.get("minPayout") is not None})
    maxs = sorted({p.get("maxPayout") for p in by.values() if p.get("maxPayout") is not None})
    return pay, rng(mins), rng(maxs), ", ".join(PLAT.get(k, k) for k in plats) or "unknown"


RULE_HEADS = {"format rules", "caption and tags", "payout checks", "posting rules", "your account", "other rules",
              "content rules", "what to make", "do", "don't", "allowed niches", "creators in", "top clips"}


def key_rules(r, cai):
    rules = []
    if r["requires_application"]:
        rules.append("application required")
    if r["types"] and "clipping" not in r["types"]:
        rules.append("listed as " + ", ".join(r["types"]))
    src = list((cai or {}).get("rules") or [])
    picked = []
    for l in src:
        ll = l.lower()
        if ll in RULE_HEADS or len(l) < 4 or len(l) > 140:
            continue
        if re.search(r"views before payout|seconds|dedicated|tag @|#ad|footage on screen|approval before|per day|english only|bio", ll):
            if l not in picked:
                picked.append(l)
    if not picked and r["guidelines"]:
        picked = [s.strip() for s in re.split(r"\n+", r["guidelines"]) if len(s.strip()) > 8][:3]
    norm = lambda x: re.sub(r"[^a-z]", "", x.lower())
    uniq = []
    for p in picked:
        appr = lambda x: "approv" in x.lower()
        if any(norm(p)[:22] == norm(u)[:22] or norm(p) in norm(u) or norm(u) in norm(p) or (appr(p) and appr(u)) for u in uniq):
            continue
        uniq.append(p)
    rules.extend(p[:110] for p in uniq[:4])
    if not src and not r["guidelines"]:
        rules.append("full brief hidden until you join")
    return "; ".join(rules) if rules else "no key rules listed publicly (full brief is on the campaign page)"


def fmt_item(i, r):
    e = lambda x: html.escape(str(x), quote=False)
    pay, mn, mx, plats = pay_lines(r)
    launch = r["launch"].astimezone(WAT).strftime("%b %-d") if r["launch"] else "unknown"
    return "\n".join([
        f"<b>{i}. {e(r['name'])}</b> ({r['score']}/100)",
        e(r["url"]),
        f"Pay: {e(pay)} | Min payout: {e(mn)} | Max per clip: {e(mx)}",
        f"Budget left: {money(r['left'])} of {money(r['budget'])} | Clippers: {r['creators'] if r['creators'] is not None else 'unknown'}",
        f"Platforms: {e(plats)}",
        f"Rules: {e(r['rules'])}",
        f"Geo: {e(r['geo'])}",
        "Nigeria payout: yes (Content Rewards pays through Whop)",
        f"Launched: {launch} | Niche fit: {e(r['fit'])}",
    ])


def split_messages(header, items, footer=""):
    msgs, cur = [], header
    for it in items:
        if len(cur) + len(it) + 2 > 3900:
            msgs.append(cur)
            cur = it
        else:
            cur = cur + "\n\n" + it if cur else it
    if footer:
        if len(cur) + len(footer) + 2 > 3900:
            msgs.append(cur)
            cur = footer
        else:
            cur += "\n\n" + footer
    msgs.append(cur)
    return msgs


# ------------------------------------------------------------------ telegram
def tg_send(text):
    tok, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not tok or not chat:
        raise RuntimeError("TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID not set")
    url = f"https://api.telegram.org/bot{tok}/sendMessage"

    def post(payload):
        req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
        last = None
        for attempt in range(5):  # retry transient network errors (e.g. connection reset)
            try:
                with urllib.request.urlopen(req, timeout=60) as r:
                    return json.loads(r.read())
            except urllib.error.HTTPError as e:
                body = e.read().decode()[:300]
                if e.code == 429 or e.code >= 500:
                    last = f"HTTP {e.code}: {body}"
                    time.sleep(3 * (attempt + 1))
                    continue
                return {"ok": False, "description": body}
            except (urllib.error.URLError, ConnectionError, TimeoutError) as e:
                last = repr(e)
                log(f"Telegram network error, retry {attempt + 1}/5: {last}")
                time.sleep(3 * (attempt + 1))
        return {"ok": False, "description": f"network error after retries: {last}"}


    res = post({"chat_id": chat, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True})
    if not res.get("ok"):
        plain = html.unescape(re.sub(r"<[^>]+>", "", text))
        res = post({"chat_id": chat, "text": plain, "disable_web_page_preview": True})
    if not res.get("ok"):
        raise RuntimeError(f"Telegram send failed: {res.get('description')}")
    return res["result"]["message_id"]


def deliver(msgs):
    if DRY_RUN:
        for m in msgs:
            log("----- MESSAGE (dry run) -----\n" + m)
        return []
    ids = []
    for m in msgs:
        ids.append(tg_send(m))
        time.sleep(1)
    log(f"Telegram: sent {len(ids)} message(s), message_id(s) {ids}")
    return ids


# ------------------------------------------------------------------ main
def load_json(path, default):
    if os.path.exists(path):
        try:
            return json.load(open(path))
        except Exception:
            pass
    return default


def main():
    now = dt.datetime.now(dt.timezone.utc)
    today = now.astimezone(WAT).strftime("%a %b %-d")
    os.makedirs(OUT_DIR, exist_ok=True)
    try:
        ids = cr.sitemap_ids()
        if len(ids) < 50:
            raise RuntimeError(f"sitemap listed only {len(ids)} campaigns")
        data, errs = cr.fetch_all(ids)
        log(f"Content Rewards: {len(ids)} campaigns in sitemap, {len(data)} pages read, {len(errs)} failed")
        if len(data) < 0.8 * len(ids):
            raise RuntimeError(f"only {len(data)} of {len(ids)} campaign pages could be read")
    except Exception as e:
        deliver([f"⚠️ Campaign Scout ({today}): couldn't read Content Rewards today ({html.escape(str(e)[:200])}). No campaign check was done."])
        return 1

    mp, _ = ca.refresh_map(MAP_PATH, log)
    json.dump(mp, open(MAP_PATH, "w"), indent=0, sort_keys=True)
    cr_to_slug = {}
    for s, c in mp.get("slug_to_cr", {}).items():
        cr_to_slug.setdefault(c, s)

    recs = build_records(data, now)
    kept, dropped = [], []
    for r in recs:
        fit, _ = niche_fit(r["name"], r["desc"], r["org"], r["cats"])
        cai = None
        if fit and clipping_ok(r) and r["status"] == "active":
            slug = cr_to_slug.get(r["id"])
            r["ca_slug"] = slug
            if slug:
                try:
                    cai = ca.page_info(slug)
                    time.sleep(0.5)
                except Exception as e:
                    log(f"ClippingAlpha page failed for {slug}: {e}")
        keep, reasons = evaluate(r, cai)
        if keep:
            r["geo"], known = geo_summary(r, cai)
            r["rules"] = key_rules(r, cai)
            r["score"] = score(r, r["geo"], known)
            kept.append(r)
        elif r.get("fit"):
            dropped.append((r["name"], reasons))
    kept.sort(key=lambda r: (-r["score"], r["name"]))
    log(f"Niche campaigns live and payable: {len(kept)}")
    for r in kept:
        log(f"  {r['score']:3d} {r['fit']:7s} {r['name'][:60]} | left {money(r['left'])} | {r['geo'][:90]}")
    log(f"Niche campaigns dropped: {len(dropped)}")
    for n, rs in dropped:
        log(f"  - {n[:60]}: {', '.join(rs)}")

    seen = load_json(SEEN_PATH, {})
    first = not seen.get("initialized")
    seen.setdefault("campaigns", {})
    seen_ids = set(seen["campaigns"].keys())
    stamp = now.isoformat(timespec="seconds")

    if first:
        header = (f"📡 <b>Campaign Scout: first run ({today})</b>\n"
                  f"Currently live in your niche: {len(kept)} clipping campaign(s), best score first.\n"
                  f"From tomorrow I'll only send campaigns that are new.")
        msgs = split_messages(header, [fmt_item(i, r) for i, r in enumerate(kept, 1)]) if kept else \
            [header + "\n\nNo live niche campaigns found today."]
        for r in recs:
            seen["campaigns"][r["id"]] = {"name": r["name"], "first_seen": stamp, "reported": r in kept}
        seen["initialized"] = True
        seen["first_run"] = stamp
    else:
        new = [r for r in kept if r["id"] not in seen_ids]
        if new:
            header = f"📡 <b>Campaign Scout ({today})</b>\n{len(new)} new clipping campaign(s) in your niche:"
            msgs = split_messages(header, [fmt_item(i, r) for i, r in enumerate(new, 1)])
        else:
            msgs = [f"📡 Campaign Scout ({today}): No new niche campaigns today. ({len(kept)} live in your niche, all already sent.)"]
        if INCLUDE_SEEN:
            old = [r for r in kept if r["id"] in seen_ids]
            if old:
                msgs += split_messages(f"📋 Still live in your niche and sent before ({len(old)}):",
                                       [fmt_item(i, r) for i, r in enumerate(old, 1)])
        for r in recs:
            seen["campaigns"].setdefault(r["id"], {"name": r["name"], "first_seen": stamp, "reported": r in new})
        for r in new:
            seen["campaigns"][r["id"]]["reported"] = True
    seen["last_run"] = stamp
    seen["last_live_niche"] = [{"id": r["id"], "name": r["name"], "score": r["score"]} for r in kept]

    deliver(msgs)
    json.dump(seen, open(SEEN_PATH, "w"), indent=1, sort_keys=True)
    json.dump({"kept": kept, "dropped": dropped}, open(os.path.join(OUT_DIR, "last_run.json"), "w"), indent=1, default=str)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        try:
            deliver([f"⚠️ Campaign Scout: today's run failed ({html.escape(str(e)[:200])})."])
        finally:
            raise
