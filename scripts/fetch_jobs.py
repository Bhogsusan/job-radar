"""Job Radar: collect relevant job ads from NAV's public job feed (arbeidsplassen.nav.no).

NAV's feed also carries many ads that are first published on Jobbnorge, Webcruiter and
employers' own sites. The script:
  1. reads the feed from `lookback_days` ago up to now, keeping the newest state of each ad
  2. keeps active ads in the configured municipalities whose title passes a broad prefilter
  3. fetches full details for those ads (cached between runs)
  4. scores relevance and fit, detects job type, deadline and Norwegian requirement
  5. writes docs/jobs.json for the web page

Standard library only, so it runs on GitHub Actions without installing anything.
"""
import html
import json
import re
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from email.utils import formatdate
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
OUT = ROOT / "docs" / "jobs.json"
CACHE = ROOT / "data" / "details_cache.json"
FEED = "https://pam-stilling-feed.nav.no"
UA = "job-radar (personal job search tool; github.com)"


# ---------- helpers ----------------------------------------------------------

def kw_regex(words):
    """Short plain words match whole words only; longer ones or phrases match as substrings."""
    parts = []
    for w in words:
        w = w.lower()
        esc = re.escape(w)
        if re.fullmatch(r"[a-zæøå]{1,3}", w):
            parts.append(r"\b" + esc + r"\b")
        else:
            parts.append(esc)
    return re.compile("|".join(parts), re.I)


TITLE_RE = kw_regex(CONFIG["title_prefilter"])
RELEVANT_RE = kw_regex(CONFIG["relevance_keywords"])
SKILL_RE = kw_regex(CONFIG["skill_keywords"])
ENTRY_RE = kw_regex(CONFIG["entry_keywords"])
SENIOR_RE = kw_regex(CONFIG["senior_keywords"])
LOCATIONS = {l.upper() for l in CONFIG["locations"]}


def get_token():
    raw = urllib.request.urlopen(
        urllib.request.Request(FEED + "/api/publicToken", headers={"User-Agent": UA}), timeout=30
    ).read().decode()
    m = re.search(r"eyJ[\w.-]+", raw)
    if not m:
        sys.exit("Could not read NAV public token")
    return m.group(0)


def get_json(url, token, headers=None, tries=3):
    h = {"Authorization": "Bearer " + token, "User-Agent": UA}
    h.update(headers or {})
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=60) as r:
                return json.load(r)
        except Exception as e:  # network hiccup: wait and retry
            if i == tries - 1:
                raise
            print(f"  retry {url}: {e}", file=sys.stderr)
            time.sleep(3 * (i + 1))


def plain(text):
    text = re.sub(r"<\s*(br|/p|/li|/h\d)\s*/?>", "\n", text or "", flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    return re.sub(r"[ \t\r\f\v]+", " ", re.sub(r"\n\s*\n+", "\n", text)).strip()


# ---------- step 1+2: walk the feed -----------------------------------------

def walk_feed(token):
    since = datetime.now(timezone.utc) - timedelta(days=CONFIG["lookback_days"])
    page = get_json(FEED + "/api/v1/feed", token, {"If-Modified-Since": formatdate(since.timestamp(), usegmt=True)})
    latest = {}
    pages = 0
    while True:
        pages += 1
        for it in page.get("items", []):
            e = it["_feed_entry"]
            latest[e["uuid"]] = e  # later entries override earlier ones
        nxt = page.get("next_url")
        if not nxt:
            break
        page = get_json(FEED + nxt, token)
    print(f"feed: {pages} pages, {len(latest)} distinct ads")
    cands = {
        u: e for u, e in latest.items()
        if e.get("status") == "ACTIVE"
        and (e.get("municipal") or "").upper() in LOCATIONS
        and TITLE_RE.search(e.get("title") or "")
    }
    print(f"candidates after location + title filter: {len(cands)}")
    return cands


# ---------- step 3: details (cached) ----------------------------------------

def fetch_details(cands, token):
    cache = {}
    if CACHE.exists():
        cache = json.loads(CACHE.read_text(encoding="utf-8"))
    todo = [u for u, e in cands.items() if cache.get(u, {}).get("sistEndret") != e.get("sistEndret")]
    print(f"details: {len(cands) - len(todo)} cached, {len(todo)} to fetch")

    def one(u):
        try:
            d = get_json(f"{FEED}/api/v1/feedentry/{u}", token)
            return u, d
        except Exception as e:
            print(f"  failed {u}: {e}", file=sys.stderr)
            return u, None

    with ThreadPoolExecutor(max_workers=4) as ex:
        for u, d in ex.map(one, todo):
            if d and d.get("ad_content"):
                # key on the feed entry's timestamp so unchanged ads are not fetched again
                ad = dict(d["ad_content"])
                ad.pop("contactList", None)  # never store contact persons' names/phones in the repo
                if isinstance(ad.get("employer"), dict):
                    ad["employer"] = {"name": ad["employer"].get("name")}
                cache[u] = {"sistEndret": cands[u].get("sistEndret"), "ad": ad}
    # keep cache small: only ads still active
    cache = {u: v for u, v in cache.items() if u in cands}
    CACHE.parent.mkdir(exist_ok=True)
    CACHE.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    return {u: cache[u]["ad"] for u in cands if u in cache}


# ---------- step 4: analyse one ad ------------------------------------------

NO_WORDS = re.compile(r"\b(og|ikke|med|som|for|til|vår|vi|du|har|skal|jobbe|stilling|søk|søker|erfaring)\b", re.I)
EN_WORDS = re.compile(r"\b(and|the|with|you|we|our|will|experience|work|team|apply|role)\b", re.I)
NOR_REQ = re.compile(
    r"(arbeidsspråk(et)?\s*(er|:)?\s*norsk"
    r"|(god|gode|meget gode|svært gode|utmerkede|flytende)\s+(muntlige?\s+og\s+skriftlige?\s+)?(norsk|norskkunnskaper|kommunikasjonsevner på norsk)"
    r"|norsk(kunnskaper)?,?\s+(både\s+)?(muntlig|skriftlig)"
    r"|(muntlig|skriftlig)(\s+og\s+(muntlig|skriftlig))?\s+på\s+norsk"
    r"|kommuni\w+\s+(godt\s+)?(både\s+)?[^.\n]{0,30}på\s+norsk"
    r"|behersk\w*\s+(norsk|et skandinavisk)"
    r"|(fluent|proficient|good command of|professional)\s+(in\s+)?(written and spoken\s+)?norwegian"
    r"|norwegian\s+(is\s+)?(required|mandatory|a must)"
    r"|norwegian\s+(language\s+)?(skills|proficiency)\s+(is|are)\s+(required|essential)"
    r"|scandinavian language\s+(is\s+)?(required|a must))",
    re.I,
)
NOR_PLUS = re.compile(r"(norsk|norwegian|scandinavian)[^.\n]{0,60}(fordel|advantage|plus|valued|ønskelig)", re.I)


def norwegian_required(text):
    if NOR_REQ.search(text):
        return "Yes"
    if NOR_PLUS.search(text):
        return "No (a plus)"
    en, no = len(EN_WORDS.findall(text)), len(NO_WORDS.findall(text))
    if en > no * 1.5:
        return "No"
    return "Not stated"


def job_type(ad, text):
    eng = (ad.get("engagementtype") or "").lower()
    ext = (ad.get("extent") or "").lower()
    t = (ad.get("title") or "") + " " + (ad.get("jobtitle") or "")
    summer = re.search(r"summer|sommer|feriejobb", t, re.I) or eng in ("sesong", "feriejobb")
    if summer:
        return "Summer job" if re.search(r"vikar", t, re.I) else "Summer internship"
    if re.search(r"\bintern(ship|s)?\b|praksisplass", t, re.I):
        return "Internship"
    if "trainee" in eng or re.search(r"trainee|graduate programme|graduate program", t, re.I):
        return "Trainee"
    if "deltid" in ext:
        return "Part-time"
    if eng in ("vikariat", "engasjement", "prosjekt"):
        return "Temporary"
    return "Full-time"


def deadline(ad):
    due = (ad.get("applicationDue") or "").strip()
    m = re.match(r"(\d{4}-\d{2}-\d{2})", due)
    if m:
        return m.group(1)
    if due:
        return "Snarest" if re.search(r"snarest|asap|fortløpende|løpende", due, re.I) else due[:20]
    return None


def years_required(text):
    nums = [int(n) for n in re.findall(r"(\d{1,2})\s*\+?\s*(?:års|år|years?)\s*(?:relevant\s+)?(?:erfaring|experience|arbeidserfaring)", text, re.I)]
    return max(nums) if nums else 0


def analyse(ad):
    title = ad.get("title") or ad.get("jobtitle") or ""
    text = plain(ad.get("description"))
    blob = f"{title}\n{text}"
    occ = " ".join(f"{c.get('level1','')} {c.get('level2','')}" for c in ad.get("occupationCategories") or [])
    relevant_hits = sorted({m.group(0).lower() for m in RELEVANT_RE.finditer(blob)})
    is_it = occ.strip().upper().startswith("IT")
    if not relevant_hits and not (is_it and re.search(r"data|analy|ai|ki\b|maskin|python", blob, re.I)):
        return None

    skills = {m.group(0).strip().lower() for m in SKILL_RE.finditer(blob)}
    entry = bool(ENTRY_RE.search(title)) or bool(re.search(r"nyutdannet|recent graduate|student|internship|sommerjobb", text[:1500], re.I))
    senior = bool(SENIOR_RE.search(title))
    yrs = years_required(text)
    nor = norwegian_required(text)
    jtype = job_type(ad, text)

    score = 1.0
    score += min(len(relevant_hits), 4) * 0.5          # how data/AI-heavy the ad is
    score += min(len(skills), 6) * 0.25                 # overlap with your skills
    if entry or jtype in ("Summer internship", "Internship", "Trainee", "Summer job", "Part-time"):
        score += 1.0
    if senior:
        score -= 2.0
    if yrs >= 5:
        score -= 1.5
    elif yrs >= 3:
        score -= 0.75
    if nor == "Yes":
        score -= 0.5
    fit = max(1, min(5, round(score)))

    loc = ad.get("workLocations") or [{}]
    city = (loc[0].get("city") or loc[0].get("municipal") or "").title()
    short = re.sub(r"\s+", " ", text)[:260].rsplit(" ", 1)[0] + "…" if len(text) > 260 else re.sub(r"\s+", " ", text)
    return {
        "id": ad["uuid"],
        "company": (ad.get("employer") or {}).get("name") or "",
        "title": title.strip(),
        "type": jtype,
        "location": city,
        "norwegian": nor,
        "deadline": deadline(ad),
        "fit": fit,
        "description": short,
        "link": ad.get("link") or f"https://arbeidsplassen.nav.no/stillinger/stilling/{ad['uuid']}",
        "apply_url": ad.get("applicationUrl") or ad.get("sourceurl") or "",
        "published": (ad.get("published") or "")[:10],
        "matched": relevant_hits[:6],
        "source": "arbeidsplassen.nav.no",
    }


# ---------- main --------------------------------------------------------------

def main():
    t0 = time.time()
    token = get_token()
    cands = walk_feed(token)
    ads = fetch_details(cands, token)

    old_first_seen = {}
    if OUT.exists():
        try:
            old_first_seen = {j["id"]: j.get("first_seen") for j in json.loads(OUT.read_text(encoding="utf-8"))["jobs"]}
        except Exception:
            pass

    today = date.today().isoformat()
    jobs = []
    for u, ad in ads.items():
        j = analyse(ad)
        if not j:
            continue
        if j["deadline"] and re.match(r"\d{4}-", j["deadline"]) and j["deadline"] < today:
            continue  # expired
        j["first_seen"] = old_first_seen.get(u) or today
        jobs.append(j)

    jobs.sort(key=lambda j: (-j["fit"], j["deadline"] or "9999"))
    OUT.write_text(json.dumps({
        "updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": "NAV arbeidsplassen public job feed (pam-stilling-feed)",
        "locations": sorted(LOCATIONS),
        "count": len(jobs),
        "jobs": jobs,
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"wrote {len(jobs)} jobs to {OUT.relative_to(ROOT)} in {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
