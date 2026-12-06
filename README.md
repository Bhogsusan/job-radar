# Job Radar

A small, free job-search dashboard with **personal profiles**. Each profile gets its own daily list of relevant jobs.

**Live site:** https://bhogsusan.github.io/job-radar/

- **Data source:** NAV's public job vacancy feed ([pam-stilling-feed](https://navikt.github.io/pam-stilling-feed/)). It covers most Norwegian job ads, including many first published on Jobbnorge, Webcruiter and employer career pages.
- **Updates:** a GitHub Actions workflow runs every morning, fetches new ads, scores them for every profile, and commits the lists to `docs/`.
- **Website:** GitHub Pages serves `docs/`: a table with filters, colour-coded status, comments and Excel export.
- **Privacy:** status, comments and jobs you add by hand are stored only in your own browser (localStorage).

FINN.no is not scraped, because its terms do not allow automated collection. Use **+ Add job** on the page to add a FINN ad by hand.

## Create your own profile

1. On the site, click **Create my profile ↗**. This opens a short form on GitHub (you need a free GitHub account).
2. Choose a **nickname**, your **fields** (Data/IT/AI, Social science, Health, Economics, Education, Engineering), extra search words, level, locations and whether jobs that require Norwegian should be ranked lower.
3. The repo owner approves the profile by adding the `approved` label.
4. GitHub builds your list and replies with your link: `https://bhogsusan.github.io/job-radar/?p=<nickname>`

To change the profile, edit the issue. To delete it, close the issue.

> **The form is public.** Use a nickname and write only job interests. Never include your full name, email or phone number.

## How a job is scored (per profile)

| Step | What happens |
|---|---|
| Location | Only municipalities in the profile's regions (`config.json` → `regions`) |
| Prefilter | The title must contain a word from the profile's fields, its own search words, or a general word like *intern, sommer, trainee* |
| Relevance | The ad must mention terms from the profile's fields or its own search words |
| Fit (1–5) | Points for field terms, skill overlap and the profile's own words. Adjusted by level: students and graduates get a bonus for entry-level roles and lose points for senior roles or many years of required experience. Profiles that rank Norwegian-required jobs lower lose 2 points on those |
| Type | Summer internship · Internship · Trainee · Part-time · Full-time · Temporary · Summer job |
| Norwegian required? | Yes / No / No (a plus) / Not stated, found from the wording of the ad |

The fields and their keywords are defined in `config.json` (`presets`). Profiles are in `profiles/*.json`.

## Run locally

```bash
python3 scripts/fetch_jobs.py
cd docs && python3 -m http.server 8000
```

Then open http://localhost:8000 (or `?p=<nickname>` for a profile). Only the Python standard library is used.
