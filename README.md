# Transonic — India Aerospace Startup Job Index

Transonic is a static, GitHub Pages-compatible vacancy index focused on **10 Indian private aerospace, space and adjacent deep-tech startups**. Government departments, public-sector undertakings and government recruitment portals are excluded.

The initial source-checked snapshot contains **74 role records across all 10 companies** (checked 3 December 2026). The page is pre-populated; it does not depend on the first scheduled collection to show vacancies.

## What is included

- Editorial-style static website with role search, company, discipline and region filters, early-career and JD-available filters.
- Exactly ten private startup employers, each with visible role cards in the initial snapshot.
- 74 source-linked listings across those employers.
- 33 records with a useful public-JD summary or role overview; other records are clearly marked as role-index/title-only when the source does not expose a usable description.
- Source provenance on each card: employer/ATS source or external discovery, with the origin label and original link.
- Separate publisher date, first indexed date and last checked date. A missing publisher date is never presented as a new posting.
- Python collector, source configuration, deduplication, archive and daily snapshots.
- GitHub Actions schedule at **06:53 IST daily** (01:23 UTC).

## Ten-company watchlist

1. Skyroot Aerospace
2. Agnikul Cosmos
3. Pixxel
4. Digantara
5. Aereo
6. Astrome Technologies
7. XDLINX Space Labs
8. SatSure
9. Manastu Space
10. GalaxEye

The list is deliberately curated and small. Listing counts are not a ranking or a measurement of total company hiring demand.

## Current source map

| Company | Source route | How the collector works |
|---|---|---|
| Skyroot Aerospace | [Official careers page](https://www.skyroot.in/careers) / Zoho Recruit | Reads public ATS data when exposed; retains the checked snapshot if the page changes. |
| Agnikul Cosmos | [Official careers page](https://www.agnikul.in/careers/) | Parses public role headings and descriptions. |
| Pixxel | [Official careers page](https://www.pixxel.space/careers) | Reads public listings and attempts to inspect the embedded job index; retains last checked roles if the widget is not readable. |
| Digantara | [Official Kula careers page](https://careers.kula.ai/digantara) | Uses the public Kula role feed where available. |
| Aereo | [Official hiring portal](https://hire.aereonauts.aereo.io/) | Parses employer hiring-page data. |
| Astrome Technologies | [Official Workable page](https://apply.workable.com/astrome-technologies/) | Uses the public Workable account feed. |
| XDLINX Space Labs | [Official jobs page](https://xdlinx.space/jobs/) | Parses public role headings. |
| SatSure | [Official careers page](https://www.satsure.co/careers/) / Keka | Public role-index records are labelled **External discovery** where a direct employer posting/JD is not exposed in the feed. |
| Manastu Space | [Official careers page](https://manastuspace.com/careers) | Parses public role descriptions, objectives and experience requirements. |
| GalaxEye | [Official careers portal](https://www.galaxeye.space/job-portal) / Zoho Recruit | Reads public ATS data when exposed; retains the checked snapshot if the embedded feed is unreadable. |

### Why these sources are not all identical

Indian startups use different recruitment systems and page structures: Zoho Recruit, Workable, Kula, Keka, custom career pages and dynamically embedded widgets. There is no universal feed. Transonic uses source-specific adapters and preserves the last checked dataset when a dynamic page fails, rather than erasing all vacancies on a temporary parsing failure.

LinkedIn is **not scraped**. Unauthorised automated extraction is not a reliable or appropriate dependency. Transonic can add an authorised partner/API route later, or use public job-board links with clear external-source labels. The optional India-wide board discovery adapter remains disabled until its pricing, permitted use and exact provider are reviewed.

## Job-description policy

- `full_summary`: enough public employer text was available to produce a concise summary and any extracted bullets.
- `overview`: a useful employer role overview was available, but not a complete structured JD.
- `role_index`: the source confirms a role title and limited metadata, but does not expose a usable JD in the indexed page.
- `title_only`: the role title is visible but no meaningful public description was accessible.

A missing JD is deliberately left missing. Transonic does not invent duties, qualifications, experience or skills. Summaries are not verbatim JDs; the original posting remains authoritative for eligibility, compensation, closing dates and application instructions.

The initial 74 records contain 24 `full_summary`, 9 `overview`, 38 `role_index` and 3 `title_only` entries. Therefore 33 have meaningful public role text summarised. This is a source-availability count, not an assessment of job quality.

## Run locally

Python is required only for the collector. The website itself is plain HTML, CSS and JavaScript.

```bash
python -m http.server 8000
```

Open `http://localhost:8000`. Do not open `index.html` via `file://`; the browser blocks the JSON fetches used by the page.

To install collector dependencies and run tests:

```bash
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
python -m py_compile scripts/collect_jobs.py
```

To run a manual collection:

```bash
python scripts/collect_jobs.py
```

The collector writes `data/jobs.json`, `data/summary.json`, `data/history.json` and `data/archive.json`.

## Deploy to GitHub Pages

1. Create a GitHub repository named `transonic` (or use another repository name).
2. Upload the **contents** of this folder to the repository root. Do not add an extra nested project folder.
3. Open **Settings → Pages** and select **Deploy from a branch**, `main`, and `/ (root)`.
4. Open the generated GitHub Pages URL. The initial 74 startup listings are already present in `data/jobs.json`.
5. Open **Actions → Refresh Transonic job index → Run workflow** to request a first manual collection.

The workflow is scheduled daily at 06:53 IST. GitHub may delay scheduled workflows, so the schedule does not guarantee execution at the exact minute or exactly every 24 hours. The first successful live workflow run is required before claiming that automated updates are operating in production.

## Daily refresh and history

The workflow runs unit tests, executes the collector and commits changed JSON files. The collector:

1. Reads only the ten configured startup companies.
2. Collects from enabled public employer/ATS sources.
3. Normalises employer aliases, title, location, dates and source provenance.
4. Rejects numeric-only titles and known page slogans such as “Build fast, test faster”.
5. Deduplicates same-company/same-role records and prefers employer-origin sources.
6. Retains the checked bootstrap snapshot during initial integration if a dynamic source cannot be parsed.
7. Keeps publisher dates separate from first-indexed and last-checked timestamps.
8. Updates the current list and daily history without inventing a hiring trend from a single baseline snapshot.

## Operational notes

- A source page can change markup or ATS provider. Review the GitHub Actions log after every deployment and update `config/sources.json` when a source moves.
- Some employers publish role titles without the complete JD; those listings are still useful leads, but the UI labels the missing content explicitly.
- Most listings in the initial snapshot do not expose a publication date. The sort selector uses publisher dates where available and does not claim undated records are newest.
- The index is not an application portal, employer endorsement or guarantee that a role remains open. Always confirm status on the original source.
- No user login or server-side database is required for this version.
