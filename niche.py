"""Niche filter: finance, crypto, trading, business, wealth, entrepreneurship, investing, AI/tech business."""
import re

CORE_CATS = {"finance", "business", "trading", "crypto", "memecoins", "crypto-trading", "day-trading",
             "forex", "banking-fintech", "entrepreneur", "business-podcast", "debt-payoff", "rental-property",
             "dropshipping", "side-hustle"}
AI_CATS = {"technology", "ai-tools", "artificial-intelligence", "saas", "developer-tools", "software"}

# Topic words. "money" only counts in phrases like "make money online", not in "earn money for every view".
CORE = re.compile(
    r"financ|crypto|bitcoin|\bbtc\b|solana|\btrad(?:e|es|er|ers|ing)\b|invest(?:ing|or|ors|ment|ments)?\b|wealth|"
    r"business|entrepreneur|stocks?\b|forex|memecoins?|start-?ups?|founders?|prop.?firms?|millionaires?|billionaires?|"
    r"econom(?:y|ics)|banking|fintech|(?:make|making|made) money|money online|passive income|side hustles?|net worth|"
    r"real estate|e-?commerce|dropship|\bcrypto\b",
    re.I)
NAME_CORE = re.compile(
    r"financ|crypto|bitcoin|\bbtc\b|\btrad(?:e|es|er|ers|ing)\b|invest|wealth|business|entrepreneur|money|stocks?\b|"
    r"forex|memecoin|start-?ups?|founder|prop.?firm|millionaire|billionaire|econom|banking|\bbanks?\b(?!as)|fintech|\bfx\b",
    re.I)
SUCCESS = re.compile(r"success|self-?made|manifest", re.I)
AI = re.compile(r"\bai\b|artificial intelligence|chatgpt|automation|\bagents?\b", re.I)
AI_BIZ = re.compile(r"business|founders?|entrepreneurs?|start-?ups?|compan(?:y|ies)|small business|sales|marketing|agenc|e-?commerce|shopify|etsy|sellers?|work", re.I)

# Off-niche even when a keyword matches.
EXCLUDE = re.compile(
    r"casino|gambl|sportsbook|\bslots?\b|blackjack|roulette|onlyfans|nsfw|hornyt|roblox|fortnite|minecraft|\bgta\b|"
    r"weight loss|glp-1|looksmax|trading cards?|card packs|panto\b|this is just a test|deranged|power ?bank|sound fx|honey hunter",
    re.I)
NON_ENGLISH = re.compile(
    r"\bclips? de\b|\bdel\b|español|espanol|\bclippe\b|schneide|bangla|kannada|\bdo digui\b|recrée|pour |"
    r"[\u0600-\u06FF\u0900-\u097F]",
    re.I)
GENERIC_MONEY = re.compile(r"\b(?:earn|make|get paid) money\b", re.I)


def niche_fit(name, desc, org, cats):
    """Return (fit, reason). fit in {'strong','good','partial',None}."""
    name = (name or "").strip()
    desc = desc or ""
    org = org or ""
    cats = set(cats or [])
    allt = f"{name} {desc} {org}"
    if EXCLUDE.search(f"{name} {desc} {' '.join(cats)}"):
        return None, "off-niche keyword"
    desc_clean = GENERIC_MONEY.sub(" ", desc)
    name_hit = bool(NAME_CORE.search(f"{name} {org}"))
    desc_hit = bool(CORE.search(desc_clean))
    cat_hit = bool(cats & CORE_CATS)
    if cat_hit and (name_hit or desc_hit):
        fit, why = "strong", "niche category + niche topic"
    elif name_hit or (cat_hit and desc_hit):
        fit, why = "good", "niche in name" if name_hit else "niche category"
    elif cats & {"finance", "trading", "crypto", "memecoins", "crypto-trading", "day-trading", "forex",
                 "banking-fintech", "entrepreneur", "business-podcast", "debt-payoff", "rental-property"}:
        fit, why = "good", "niche category"
    elif cat_hit:
        return None, "business category only, no niche topic"
    elif desc_hit and len(CORE.findall(desc_clean)) >= 2:
        fit, why = "good", "niche topic in description"
    elif SUCCESS.search(allt) and re.search(r"business|compan|entrepreneur|wealth|money|success", desc, re.I):
        fit, why = "partial", "success/wealth talks"
    elif (AI.search(allt) or cats & AI_CATS) and AI.search(allt) and AI_BIZ.search(desc) \
            and len(AI_BIZ.findall(desc)) + len(CORE.findall(desc)) >= 2:
        fit, why = "partial", "AI/tech business"
    else:
        return None, "not niche"
    if NON_ENGLISH.search(f"{name} {desc}"):
        why += "; non-English"
        fit = {"strong": "good", "good": "partial", "partial": "partial"}[fit]
    return fit, why
