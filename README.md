# Security incidents in the news

A dashboard of cyber incidents reported in the news, merged across sources and tagged by type, sector and region. It updates itself every 6 hours with GitHub Actions and is published with GitHub Pages.

**Live page:** https://ramon-hub.github.io/security-incidents-dashboard/

## Files

| File | What it does |
| --- | --- |
| `incidents.html` | The dashboard. It reads `data/incidents.json`; opened as a local file it shows the last saved snapshot. |
| `data/incidents.json` | The data, plus the settings: `sources` (feeds to read) and `keep_days` (default 120). |
| `scripts/update_incidents.py` | Reads the news RSS feeds, keeps incident headlines, merges the same story across sources, tags it, and writes `data/incidents.json`. Standard library only. |
| `.github/workflows/update-incidents.yml` | Runs the script every 6 hours, commits new incidents and deploys the page. |

## Sources and settings

Edit `data/incidents.json`:

- `sources`: add or remove feeds (`{"name": "...", "url": "..."}`). Any RSS or Atom feed works. The defaults are BleepingComputer, The Record, SecurityWeek, The Hacker News and Security.nl (Dutch).
- `keep_days`: how long incidents stay on the page.

## How it decides what counts

- **Kept:** headlines about ransomware attacks, data breaches and leaks, cyberattacks and hacks, DDoS and supply-chain compromises, in English and Dutch.
- **Skipped:** research, opinion, how-tos, round-ups, funding and vendor news.
- **Merged:** the same story from several sources becomes one incident with all source links, when the organisation matches or the headlines largely overlap within 5 days.
- **Organisation, sector and region** are matched from the headline and the feed summary, so expect occasional misses. Only the headline and the link are stored, never article text.

Treat the list as a pointer to news coverage, not confirmed facts. Check the article before you rely on an incident.

## Test locally

```
python scripts/update_incidents.py                    # live feeds
python scripts/update_incidents.py --file saved.xml   # a saved feed
python -m http.server 8000                            # then open http://localhost:8000/incidents.html
```
