"""Turn a submitted 'profile' issue form into profiles/<nickname>.json (or delete it).

Reads the issue from environment variables (never from the shell command line), so text in the
issue cannot run as code. Usage:
  ISSUE_BODY=... ISSUE_NUMBER=... ACTION=save|delete python scripts/profile_from_issue.py
Prints the profile id on success. Exits non-zero with a message on invalid input.
"""
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
PROFILES = ROOT / "profiles"
ID_RE = re.compile(r"^[a-z0-9-]{2,30}$")
LABEL_TO_FIELD = {v["label"]: k for k, v in CONFIG["presets"].items()}
LEVELS = {"Student / summer job / internship": "student", "New graduate / junior": "graduate", "Experienced": "experienced"}


def sections(body):
    """Issue forms render as '### Heading' followed by the answer."""
    out, cur = {}, None
    for line in (body or "").replace("\r\n", "\n").split("\n"):
        m = re.match(r"^###\s+(.+?)\s*$", line)
        if m:
            cur = m.group(1)
            out[cur] = []
        elif cur:
            out[cur].append(line)
    return {k: "\n".join(v).strip() for k, v in out.items()}


def value(s):
    return "" if s in ("", "_No response_", "None") else s


def checked(s):
    return [m.group(1).strip() for m in re.finditer(r"^- \[[xX]\]\s+(.+)$", s or "", re.M)]


def words(s, limit=25):
    items = [w.strip()[:40] for w in re.split(r"[,\n;]", value(s)) if w.strip()]
    clean = [w for w in items if re.fullmatch(r"[\wæøåÆØÅéèü .+#/&'-]{1,40}", w)]
    return clean[:limit]


def find_by_issue(number):
    for f in PROFILES.glob("*.json"):
        try:
            if json.loads(f.read_text(encoding="utf-8")).get("issue") == number:
                return f
        except Exception:
            pass
    return None


def main():
    number = int(os.environ["ISSUE_NUMBER"])
    action = os.environ.get("ACTION", "save")
    existing = find_by_issue(number)

    if action == "delete":
        if existing:
            existing.unlink()
            print(existing.stem)
        return

    s = sections(os.environ.get("ISSUE_BODY", ""))
    pid = value(s.get("Nickname", "")).strip().lower()
    if not ID_RE.match(pid) or pid == "default" or pid == "index":
        sys.exit(f"Invalid nickname '{pid}'. Use 2-30 lowercase letters, numbers or dashes.")
    target = PROFILES / f"{pid}.json"
    if target.exists() and json.loads(target.read_text(encoding="utf-8")).get("issue") != number:
        sys.exit(f"The nickname '{pid}' is already taken. Edit the issue and choose another one.")

    fields = [LABEL_TO_FIELD[l] for l in checked(s.get("Fields")) if l in LABEL_TO_FIELD]
    regions = [r for r in checked(s.get("Locations")) if r in CONFIG["regions"]]
    profile = {
        "id": pid,
        "name": pid,
        "fields": fields or ["data_ai"],
        "keywords": words(s.get("Extra search words")),
        "exclude": words(s.get("Words to exclude")),
        "level": LEVELS.get(value(s.get("Level", "")), "student"),
        "regions": regions or ["Oslo area"],
        "avoid_norwegian": value(s.get("Norwegian language", "")).startswith("Rank jobs"),
        "issue": number,
    }
    if existing and existing != target:  # nickname changed: remove the old file
        existing.unlink()
    target.write_text(json.dumps(profile, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(pid)


if __name__ == "__main__":
    main()
