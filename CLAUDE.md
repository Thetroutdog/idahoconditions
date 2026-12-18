# Idaho Conditions: notes for Claude sessions

This repo is public. Never add names of people, email addresses, machine paths, secret values or account URLs to anything you commit.

## What this is
An Astro static site (idahoconditions.com) fed by Python fetchers. Node 22, Python 3.11+ (the workflow uses 3.12).

## Commands
- Setup: `npm ci`
- Offline tests (work in a fresh clone, no keys):
  - `python3 scripts/test_fetchers.py`
  - `python3 scripts/test_status.py`
  - `node scripts/test_fire_ui.mjs`
  - `python3 scripts/brief/selftest.py`
- Build: `npm run build` (uses the sample data when there is no live data).
- After the build the workflow runs `python3 scripts/publish_monitor.py` and `python3 scripts/publish_status.py`. Both need `data/conditions.json`, which only `./scripts/refresh_all.sh` creates, so skip them unless that file exists.
- Don't run the fetchers or `refresh_all.sh` in a cloud session: they need API keys and agency network access.

## Deploy = merge
- A push or merge to `main` runs "Refresh and deploy" and publishes the live site within minutes. A Cloudflare Worker also starts that workflow from `main` every 30 minutes, so a bad commit on `main` is live within half an hour. A push to `dev` makes a private preview.
- No tests run on pull requests. Run the offline tests and `npm run build` yourself first.
- Work on a branch; don't push to `main`; open a pull request. Keep the change small and say in the PR what passed.

## Never commit
- Keys, tokens, `.env*`, `secrets/` (except `secrets/.env.example`), `data/conditions.json`, `data/parts/`, `dist/`.
- Fetchers read keys from the environment variables named in `secrets/.env.example`. Don't add new secrets.
- Don't touch `.github/workflows/refresh.yml` or `workers/refresh-timer/` unless the task says to. Never add a `schedule:` to the workflow: the Worker is the timer, and a second one runs everything twice.

## Notes live outside the repo
The changelog, project notes and backlog are in a private folder a cloud session can't see. Put the changelog entry in the PR description under a "Changelog:" heading: what changed, why, files touched, how it was tested. No private details. The owner copies it into the real changelog.

## Rules for the code and data
- Keep the fetchers' failure behavior: one failing source must not stop the others or the deploy. Keep the last good data and let the page say it is out of date. `scripts/source_health.py` fails the run only when every source is down.
- Honest numbers: never invent, smooth or guess data. Label sources and times. "Unknown" beats a guess. Say so when data is stale. The site is not safety guidance.
- Ski status is a weekly hand-maintained file, `data/ski_status.json`. When given new JSON for it: replace the file exactly as given, check that it is valid JSON and that every key under `spots` is a ski spot id in `data/spots.json` or `data/spots_extra.json`, run `npm run build`, and change nothing else. Rows older than 9 days show "Check the area".
- Ask first: new features, new dependencies and structure changes need the owner's OK. Raise a question instead of coding. Make the smallest fix that works.
- Reader-facing times are America/Boise; the Worker cron is UTC.
- Site copy is plain and factual, no hype.
