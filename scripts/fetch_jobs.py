"""Job Radar: build personal job lists from NAV's public job feed (arbeidsplassen.nav.no).

NAV's feed also carries many ads first published on Jobbnorge, Webcruiter and employer sites.
One run:
  1. loads every profile in profiles/*.json
  2. reads the feed from `lookback_days` ago, keeping the newest state of each ad
  3. keeps active ads in any profile's regions whose title passes any profile's prefilter
  4. fetches full details for those ads (cached between runs)
  5. scores the ads separately for each profile and writes one JSON file per profile:
       default profile -> docs/jobs.json, others -> docs/p/<id>.json, plus docs/p/index.json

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
DOCS = ROOT / "docs"
CACHE = ROOT / "data" / "details_cache.json"
FEED = "https://pam-stilling-feed.nav.no"
UA = "job-radar (personal job search tool; github.com)"
ID_RE = re.compile(r"^[a-z0-9-]{2,30}$")


# ---------- helpers ----------------------------------------------------------

def kw_regex(words):
    """Short plain words match whole words only; longer ones or phrases match as substrings."""
    parts = []
    for w in {w.strip().lower() for w in words if w and w.strip()}:
        esc = re.escape(w)
        parts.append(r"\b" + esc + r"\b" if re.fullmatch(r"[a-zæøå]{1,3}", w) else esc)
    return re.compile("|".join(sorted(parts)) or r"(?!x)x", re.I)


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
        except Exception as e:
            if i == tries - 1:
                raise
            print(f"  retry {url}: {e}", file=sys.stderr)
            time.sleep(3 * (i + 1))


def plain(text):
    text = re.sub(r"<\s*(br|/p|/li|/h\d)\s*/?>", "\n", text or "", flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    return re.sub(r"[ \t\r\f\v]+", " ", re.sub(r"\n\s*\n+", "\n", text)).strip()


# ---------- profiles ----------------------------------------------------------

ENTRY_RE = kw_regex(CONFIG["entry_keywords"])
SENIOR_RE = kw_regex(CONFIG["senior_keywords"])


class Profile:
    def __init__(self, d):
        self.id = d["id"]
        self.name = d.get("name") or d["id"]
        self.fields = [f for f in d.get("fields", []) if f in CONFIG["presets"]] or ["data_ai"]
        self.level = d.get("level", "student")
        self.avoid_norwegian = bool(d.get("avoid_norwegian"))
        self.output = d.get("output") or f"p/{self.id}.json"
        regions = d.get("regions") or ["Oslo area"]
        self.regions = [r for r in regions if r in CONFIG["regions"]] or ["Oslo area"]
        self.municipalities = {m for r in self.regions for m in CONFIG["regions"][r]}
        presets = [CONFIG["presets"][f] for f in self.fields]
        own = [k for k in d.get("keywords", []) if k.strip()]
        self.keywords = own
        self.title_re = kw_regex(CONFIG["common_title_words"] + own + [w for p in presets for w in p["title"]])
        self.relevant_re = kw_regex(own + [w for p in presets for w in p["relevant"]])
        self.skill_re = kw_regex([w for p in presets for w in p["skills"]])
        self.own_re = kw_regex(own)
        self.exclude_re = kw_regex(d.get("exclude", [])) if d.get("exclude") else None

    def public(self):
        return {"id": self.id, "name": self.name, "fields": [CONFIG["presets"][f]["label"] for f in self.fields],
                "level": self.level, "regions": self.regions, "keywords": self.keywords}


def load_profiles():
    profiles = []
    for f in sorted((ROOT / "profiles").glob("*.json")):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            if not ID_RE.match(d.get("id", "")):
                raise ValueError("bad id")
            profiles.append(Profile(d))
        except Exception as e:
            print(f"skipping profile {f.name}: {e}", file=sys.stderr)
    return profiles


# ---------- feed --------------------------------------------------------------

def walk_feed(token, profiles):
    since = datetime.now(timezone.utc) - timedelta(days=CONFIG["lookback_days"])
    page = get_json(FEED + "/api/v1/feed", token, {"If-Modified-Since": formatdate(since.timestamp(), usegmt=True)})
    latest, pages = {}, 0
    while True:
        pages += 1
        for it in page.get("items", []):
            e = it["_feed_entry"]
            latest[e["uuid"]] = e
        nxt = page.get("next_url")
        if not nxt:
            break
        page = get_json(FEED + nxt, token)
    print(f"feed: {pages} pages, {len(latest)} distinct ads")
    cands = {}
    for u, e in latest.items():
        if e.get("status") != "ACTIVE":
            continue
        mun, title = (e.get("municipal") or "").upper(), e.get("title") or ""
        if any(mun in p.municipalities and p.title_re.search(title) for p in profiles):
            cands[u] = e
    print(f"candidates for {len(profiles)} profile(s): {len(cands)}")
    return cands


SLIM_KEYS = ("uuid", "title", "jobtitle", "applicationDue", "engagementtype", "extent", "link",
             "applicationUrl", "sourceurl", "published", "occupationCategories")


def slim(ad):
    """Keep only what scoring needs; never store contact persons."""
    s = {k: ad.get(k) for k in SLIM_KEYS}
    s["employer"] = (ad.get("employer") or {}).get("name") or ""
    loc = (ad.get("workLocations") or [{}])[0]
    s["city"] = loc.get("city") or loc.get("municipal") or ""
    s["municipal"] = (loc.get("municipal") or "").upper()
    s["text"] = plain(ad.get("description"))[:8000]
    return s


def fetch_details(cands, token):
    cache = {}
    if CACHE.exists():
        try:
            cache = json.loads(CACHE.read_text(encoding="utf-8"))
        except Exception:
            cache = {}
    todo = [u for u, e in cands.items() if cache.get(u, {}).get("sistEndret") != e.get("sistEndret")]
    print(f"details: {len(cands) - len(todo)} cached, {len(todo)} to fetch")

    def one(u):
        try:
            return u, get_json(f"{FEED}/api/v1/feedentry/{u}", token)
        except Exception as e:
            print(f"  failed {u}: {e}", file=sys.stderr)
            return u, None

    with ThreadPoolExecutor(max_workers=4) as ex:
        for u, d in ex.map(one, todo):
            if d and d.get("ad_content"):
                cache[u] = {"sistEndret": cands[u].get("sistEndret"), "ad": slim(d["ad_content"])}
    cache = {u: v for u, v in cache.items() if u in cands}
    CACHE.parent.mkdir(exist_ok=True)
    CACHE.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    return {u: cache[u]["ad"] for u in cands if u in cache}


# ---------- analysis ----------------------------------------------------------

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
    if len(EN_WORDS.findall(text)) > len(NO_WORDS.findall(text)) * 1.5:
        return "No"
    return "Not stated"


def job_type(ad, text):
    eng = (ad.get("engagementtype") or "").lower()
    ext = (ad.get("extent") or "").lower()
    t = f"{ad.get('title') or ''} {ad.get('jobtitle') or ''}"
    if re.search(r"summer|sommer|feriejobb", t, re.I) or eng in ("sesong", "feriejobb"):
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
    nums = re.findall(r"(\d{1,2})\s*\+?\s*(?:års|år|years?)\s*(?:relevant\s+)?(?:erfaring|experience|arbeidserfaring)", text, re.I)
    return max(map(int, nums)) if nums else 0


def analyse(ad, p):
    title = ad.get("title") or ad.get("jobtitle") or ""
    if ad.get("municipal") not in p.municipalities or not p.title_re.search(title):
        return None
    if p.exclude_re and p.exclude_re.search(title):
        return None
    text = ad.get("text") or ""
    blob = f"{title}\n{text}"
    rel = sorted({m.group(0).lower() for m in p.relevant_re.finditer(blob)})
    occ = " ".join(f"{c.get('level1', '')} {c.get('level2', '')}" for c in ad.get("occupationCategories") or [])
    it_data = "data_ai" in p.fields and occ.strip().upper().startswith("IT") and re.search(r"data|analy|\bai\b|\bki\b|maskin|python", blob, re.I)
    if not rel and not it_data:
        return None

    skills = {m.group(0).strip().lower() for m in p.skill_re.finditer(blob)}
    own = {m.group(0).lower() for m in p.own_re.finditer(blob)} if p.keywords else set()
    entry = bool(ENTRY_RE.search(title)) or bool(re.search(r"nyutdannet|recent graduate|student|internship|sommerjobb", text[:1500], re.I))
    senior = bool(SENIOR_RE.search(title))
    yrs = years_required(text)
    nor = norwegian_required(text)
    jtype = job_type(ad, text)
    entry_type = jtype in ("Summer internship", "Internship", "Trainee", "Summer job", "Part-time")

    score = 1.0 + min(len(rel), 4) * 0.5 + min(len(skills), 6) * 0.25 + min(len(own), 3) * 0.75
    if p.level == "student":
        score += 1.0 if (entry or entry_type) else 0
        score -= 2.0 if senior else 0
        score -= 1.5 if yrs >= 5 else 0.75 if yrs >= 3 else 0
    elif p.level == "graduate":
        score += 0.75 if (entry or jtype == "Trainee") else 0
        score -= 1.5 if senior else 0
        score -= 1.0 if yrs >= 5 else 0.5 if yrs >= 3 else 0
    if nor == "Yes":
        score -= 2.0 if p.avoid_norwegian else 0.25
    fit = max(1, min(5, round(score)))

    short = re.sub(r"\s+", " ", text)
    short = short[:260].rsplit(" ", 1)[0] + "…" if len(short) > 260 else short
    return {
        "id": ad["uuid"], "company": ad.get("employer") or "", "title": title.strip(), "type": jtype,
        "location": (ad.get("city") or "").title(), "norwegian": nor, "deadline": deadline(ad), "fit": fit,
        "description": short,
        "link": ad.get("link") or f"https://arbeidsplassen.nav.no/stillinger/stilling/{ad['uuid']}",
        "apply_url": ad.get("applicationUrl") or ad.get("sourceurl") or "",
        "published": (ad.get("published") or "")[:10], "matched": (rel + sorted(own))[:6],
        "source": "arbeidsplassen.nav.no",
    }


# ---------- main --------------------------------------------------------------

def write_profile(p, ads, today, now):
    out = DOCS / p.output
    out.parent.mkdir(parents=True, exist_ok=True)
    first_seen = {}
    if out.exists():
        try:
            first_seen = {j["id"]: j.get("first_seen") for j in json.loads(out.read_text(encoding="utf-8"))["jobs"]}
        except Exception:
            pass
    jobs = []
    for u, ad in ads.items():
        j = analyse(ad, p)
        if not j or (j["deadline"] and re.match(r"\d{4}-", j["deadline"]) and j["deadline"] < today):
            continue
        j["first_seen"] = first_seen.get(u) or today
        jobs.append(j)
    jobs.sort(key=lambda j: (-j["fit"], j["deadline"] or "9999"))
    out.write_text(json.dumps({"updated": now, "profile": p.public(), "count": len(jobs),
                               "source": "NAV arbeidsplassen public job feed (pam-stilling-feed)", "jobs": jobs},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"  {p.id}: {len(jobs)} jobs -> docs/{p.output}")
    return len(jobs)


def main():
    t0 = time.time()
    profiles = load_profiles()
    if not profiles:
        sys.exit("No profiles found")
    token = get_token()
    ads = fetch_details(walk_feed(token, profiles), token)
    today, now = date.today().isoformat(), datetime.now(timezone.utc).isoformat(timespec="seconds")
    index = []
    for p in profiles:
        n = write_profile(p, ads, today, now)
        if p.id != "default":
            index.append({"id": p.id, "name": p.name, "fields": p.public()["fields"], "count": n})
    # remove lists of deleted profiles
    keep = {f"{p.id}.json" for p in profiles}
    (DOCS / "p").mkdir(exist_ok=True)
    for f in (DOCS / "p").glob("*.json"):
        if f.name != "index.json" and f.name not in keep:
            f.unlink()
    (DOCS / "p" / "index.json").write_text(json.dumps({"updated": now, "profiles": index}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"done in {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
