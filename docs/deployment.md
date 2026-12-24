# Deployment

GitHub Actions scrapes every day and publishes the site to GitHub Pages.

**Setup:** Settings → Pages → Source: **GitHub Actions**.

## Daily workflows

| Workflow | Scrapes | Time |
|---|---|---|
| `.github/workflows/daily-rent.yml` | rentals | 05:00 UTC |
| `.github/workflows/daily-buy.yml` | flats for sale | 17:00 UTC |

You can also start either one by hand. Both call the reusable `scrape.yml` and share the `data-db` concurrency group, so they never write the database at the same time. Each run:

1. Restores `flatprice.db` from the orphan `data` branch. The first run creates that branch.
2. Runs `xvfb-run uv run flatprice run --offer rent|buy`, which uses headful Chrome on a virtual display. Listings of the other offer type are untouched (delisting is per search).
3. Commits the database back to `data` and deploys `dist/` to GitHub Pages.

## When something fails

- If any search fails, the run continues with the others.
- If zero listings are scraped, the job fails and the current site stays up.
- If too much of a run looks manipulated, the site is not rebuilt, see [Data quality](data-quality.md#what-flags-do).
- Screenshots of blocked pages are uploaded as the `debug-rent` / `debug-buy` artifact.

## If DataDome blocks GitHub's IPs

**Option 1: proxy.** Add a `PROXY_URL` secret (`http://user:pass@host:port`), ideally a residential proxy. Only the browser (homegate) uses it. Flatfox and tutti go direct; set `FLATFOX_PROXY_URL` if flatfox ever needs one.

To keep paid traffic low:

- The browser loads no images and blocks fonts, media and trackers (`scrape.block_resources`, `blocked_url_patterns`) without disabling its HTTP cache.
- The Chrome profile (cookies + cache) is kept between CI runs.
- After `scrape.max_blocked_searches` blocked searches in a row, a portal's remaining searches are skipped.
- Each run logs the browser traffic per search and in total (`browser traffic X MB`).

**Option 2: self-hosted runner.** Set the repo variable `RUNNER=self-hosted` and register a runner (any machine with Chrome).

## Production database

- `just db-pull` downloads the database from the `data` branch.
- `just db-push` uploads the local one there. It refuses if the `data` branch moved since the pull, or if the code on `main` does not know the database's schema version yet.
