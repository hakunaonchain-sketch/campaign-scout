"""ClippingAlpha public pages (no login). Used only to enrich Content Rewards campaigns with
audience/geo rules, stalled/paused labels and brief rules that Content Rewards hides until you join.
Every ClippingAlpha campaign page links out to the original Content Rewards campaign through
/go/<id>, which redirects to contentrewards.com/c/campaigns/<uuid>; that gives an exact mapping."""
import html, json, os, re, time, urllib.request, urllib.error

UA = "CampaignScout/1.0 (+https://github.com/hakunaonchain-sketch/campaign-scout)"
LIVE_SITEMAP = "https://clippingalpha.com/sitemaps/campaigns-live.xml"
MAP_MAX_AGE_DAYS = 3


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


_opener = urllib.request.build_opener(NoRedirect)


def get(url, tries=4, timeout=40, follow=True):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            op = urllib.request.urlopen if follow else _opener.open
            with op(req, timeout=timeout) as r:
                return r.read().decode("utf-8", "replace"), dict(r.headers), r.status
        except urllib.error.HTTPError as e:
            if e.code in (301, 302, 303, 307, 308) and not follow:
                return "", dict(e.headers), e.code
            last = e
            if e.code in (404, 410):
                return None, {}, e.code
            if e.code == 429:
                time.sleep(10 * (i + 1))
                continue
        except Exception as e:
            last = e
        time.sleep(2 * (i + 1))
    raise RuntimeError(f"GET failed {url}: {last}")


def text_lines(h):
    t = re.sub(r"<script.*?<\/script>|<style.*?</style>", "", h, flags=re.S)
    return [l.strip() for l in html.unescape(re.sub(r"<[^>]+>", "\n", t)).splitlines() if l.strip()]


def live_slugs():
    xml, _, _ = get(LIVE_SITEMAP)
    out = []
    for m in re.finditer(r"clippingalpha\.com/campaigns/([^<\s]+)", xml or ""):
        s = m.group(1).strip("/")
        if s not in out:
            out.append(s)
    return out


def cr_id_for(slug):
    """Return (board, state, cr_uuid or None)."""
    md, _, _ = get(f"https://clippingalpha.com/campaigns/{slug}.md")
    if not md:
        return None, None, None
    board = (re.search(r"^- Clipping platform: (.*)$", md, re.M) or [None, None])[1]
    state = (re.search(r"^- State: (.*)$", md, re.M) or [None, None])[1]
    if board != "Content Rewards":
        return board, state, None
    page, _, _ = get(f"https://clippingalpha.com/campaigns/{slug}")
    g = re.search(r"/go/(\d+)", page or "")
    if not g:
        return board, state, None
    _, hdrs, _ = get(f"https://clippingalpha.com/go/{g.group(1)}", follow=False)
    loc = hdrs.get("Location") or hdrs.get("location") or ""
    m = re.search(r"contentrewards\.com/c/campaigns/([0-9a-f-]{36})", loc)
    return board, state, (m.group(1) if m else None)


def load_map(path):
    if os.path.exists(path):
        try:
            return json.load(open(path))
        except Exception:
            pass
    return {"built_at": 0, "slug_to_cr": {}, "checked": []}


def refresh_map(path, log=print):
    """Map ClippingAlpha slug -> Content Rewards uuid. Only new slugs are looked up."""
    mp = load_map(path)
    try:
        slugs = live_slugs()
    except Exception as e:
        log(f"ClippingAlpha sitemap unavailable: {e}")
        return mp, False
    checked = set(mp.get("checked", []))
    todo = [s for s in slugs if s not in checked]
    log(f"ClippingAlpha: {len(slugs)} live slugs, {len(todo)} new to map")
    for s in todo:
        try:
            board, state, cid = cr_id_for(s)
        except Exception as e:
            log(f"  map failed {s}: {e}")
            continue
        checked.add(s)
        if cid:
            mp["slug_to_cr"][s] = cid
        time.sleep(0.6)
    mp["checked"] = sorted(checked)
    mp["built_at"] = int(time.time())
    return mp, True


def page_info(slug):
    """Header chips (geo, stalled/paused), state, and rule lines from a ClippingAlpha campaign page."""
    page, _, _ = get(f"https://clippingalpha.com/campaigns/{slug}")
    md, _, _ = get(f"https://clippingalpha.com/campaigns/{slug}.md")
    if not page:
        return None
    L = text_lines(page)
    hdr = []
    if "Promo art" in L:
        i = L.index("Promo art")
        hdr = L[i + 1:i + 18]
        end = next((k for k, l in enumerate(hdr) if l in ("CPM", "Per post", "Pay", "Per video")), len(hdr))
        hdr = hdr[:end]
    state = (re.search(r"^- State: (.*)$", md or "", re.M) or [None, None])[1]
    geo = [l for l in hdr if re.search(r"viewers in|views count from|audience", l, re.I)
           and not re.search(r"regulated", l, re.I)]
    # rules block: from the first rules heading to "Top clips"
    rules = []
    starts = [k for k, l in enumerate(L) if l in ("Format rules", "Caption and tags", "Payout checks", "Content rules")]
    if starts:
        k = starts[0]
        # back up to include earlier rule headings in the same block
        while k > 0 and L[k - 1] in ("What to make", "Do", "Don't", "Rules"):
            k -= 1
        for l in L[k:]:
            if l in ("Top clips",):
                break
            rules.append(l)
    return {"state": state, "stalled": "STALLED" in hdr, "paused": "PAUSED" in hdr, "geo": geo,
            "header": hdr, "rules": rules, "text": L}
