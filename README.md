# Job Radar

A small, free job-search dashboard for data, AI and internship jobs around Oslo.

- **Data source:** NAV's public job vacancy feed ([pam-stilling-feed](https://navikt.github.io/pam-stilling-feed/)). It covers most Norwegian job ads, including many first published on Jobbnorge, Webcruiter and employer career pages.
- **Updates:** a GitHub Actions workflow runs every morning, fetches new ads, scores them and commits `docs/jobs.json`.
- **Website:** GitHub Pages serves `docs/`: a table with filters, colour-coded status, comments and Excel export.
- **Privacy:** status, comments and jobs you add by hand are stored only in your own browser (localStorage). Nothing personal is committed to the repo.

FINN.no is not scraped, because its terms do not allow automated collection. Use **+ Add job** on the page to add a FINN ad by hand.

## How a job is scored

| Step | What happens |
|---|---|
| Location | Only municipalities listed in `config.json` (default: Oslo, Bærum, Asker, Lillestrøm, Nordre Follo, Lørenskog) |
| Prefilter | The title must contain a broad keyword (data, analyse, AI, intern, sommer, trainee …) |
| Relevance | The ad must mention data/AI/analytics terms, or be an IT job about data |
| Fit (1–5) | Points for data/AI terms and skill overlap (Python, SQL, statistics, ML, Tableau …), and for student, intern or junior roles. Points are taken off for senior titles, many years of required experience, and required Norwegian |
| Type | Summer internship · Internship · Trainee · Part-time · Full-time · Temporary |
| Norwegian required? | Yes / No / No (a plus) / Not stated, found from the wording of the ad |

Change keywords and locations in `config.json`. No code changes are needed.

## Run locally

```bash
python3 scripts/fetch_jobs.py
cd docs && python3 -m http.server 8000
```

Then open http://localhost:8000. Only the Python standard library is used.
