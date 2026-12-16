"""Content Rewards public pages (no login): sitemap + campaign page JSON."""
import json, re, time, urllib.request, urllib.error
from concurrent.futures import ThreadPoolExecutor

UA = "Mozilla/5.0 (compatible; CampaignScout/1.0; +https://github.com/hakunaonchain-sketch/campaign-scout)"
SITEMAP = "https://contentrewards.com/sitemap-campaigns.xml"
PAGE = "https://contentrewards.com/c/campaigns/{}"

def get(url, tries=4, timeout=40):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            last = e
            if e.code in (404, 410):
                return None
        except Exception as e:
            last = e
        time.sleep(2 * (i + 1))
    raise RuntimeError(f"GET failed {url}: {last}")

def sitemap_ids():
    xml = get(SITEMAP)
    ids = []
    for m in re.finditer(r"contentrewards\.com/c/campaigns/([0-9a-f-]{36})", xml or ""):
        if m.group(1) not in ids:
            ids.append(m.group(1))
    return ids

def flight(h):
    buf = []
    for c in re.findall(r"self\.__next_f\.push\((\[.*?\])\)</script>", h, flags=re.S):
        try:
            a = json.loads(c)
            if len(a) > 1 and isinstance(a[1], str):
                buf.append(a[1])
        except Exception:
            pass
    return "".join(buf)

def _query(b, key):
    i = b.find(key)
    if i < 0:
        return None
    j = b.rfind('"state":', 0, i)
    if j < 0:
        return None
    try:
        return json.JSONDecoder().raw_decode(b[j + 8:])[0].get("data")
    except Exception:
        return None

def fetch_campaign(cid):
    h = get(PAGE.format(cid))
    if not h:
        return None
    b = flight(h)
    d = _query(b, '"queryKey":["campaigns","detail","%s"]' % cid)
    c = _query(b, '"queryKey":["campaigns","discover-card","%s"]' % cid)
    if not d:
        return None
    return {"detail": d, "card": c}

def fetch_all(ids, workers=6):
    out, errs = {}, []
    def one(cid):
        try:
            return cid, fetch_campaign(cid), None
        except Exception as e:
            return cid, None, str(e)
    with ThreadPoolExecutor(workers) as ex:
        for cid, data, err in ex.map(one, ids):
            if data:
                out[cid] = data
            else:
                errs.append((cid, err or "no data"))
    return out, errs
