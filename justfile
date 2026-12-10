# flat-price tasks. `just` lists them.

set shell := ["bash", "-euo", "pipefail", "-c"]

db := "data/flatprice.db"
db_base := "data/.db-base"

default:
    @just --list --unsorted

# Install dependencies (and Chrome for homegate if missing)
sync:
    uv sync
    command -v google-chrome >/dev/null || [ -d "/Applications/Google Chrome.app" ] || uv run playwright install chrome

# Python + JS tests
test:
    uv run pytest -q
    node --test tests/js/*.test.mjs

# Scrape every configured search (extra args go to `flatprice scrape`, e.g. --portal flatfox)
scrape *args:
    uv run flatprice scrape {{ args }}

# Scrape rentals only
scrape-rent *args:
    uv run flatprice scrape --offer rent {{ args }}

# Scrape flats for sale only (opens a visible Chrome for homegate)
scrape-buy *args:
    uv run flatprice scrape --offer buy {{ args }}

# Top rentals (e.g. `just analyze --top 50`)
analyze *args:
    uv run flatprice analyze {{ args }}

# Top flats for sale
analyze-buy *args:
    uv run flatprice analyze --buy {{ args }}

# Recompute data-quality flags and report
quality *args:
    uv run flatprice quality {{ args }}

# Build the static site into dist/
build *args:
    uv run flatprice build {{ args }}

# Serve dist/ on http://127.0.0.1:PORT
serve port="8000":
    uv run flatprice serve --port {{ port }}

# Build, then serve
site port="8000": build
    just serve {{ port }}

# Daily job: scrape + build + vacuum
run *args:
    uv run flatprice run {{ args }}

# Import an old homegate CSV as a seed run
seed csv:
    uv run flatprice seed {{ csv }}

# Schema version, listings per offer type and latest runs of the local database
db-info:
    @sqlite3 {{ db }} "SELECT 'schema v' || user_version FROM pragma_user_version;"
    @sqlite3 -header -column {{ db }} "SELECT offer_type, COUNT(*) AS listings FROM listings GROUP BY 1;" 2>/dev/null \
      || sqlite3 -header -column {{ db }} "SELECT 'rent' AS offer_type, COUNT(*) AS listings FROM listings;"
    @sqlite3 -header -column {{ db }} "SELECT id, started_at, status, n_listings FROM runs ORDER BY id DESC LIMIT 5;"

# Download the production database from the `data` branch (keeps a .bak of the local one)
db-pull:
    git fetch -q origin data
    mkdir -p data
    if [ -f {{ db }} ]; then cp {{ db }} {{ db }}.bak; fi
    git show origin/data:flatprice.db > {{ db }}
    git rev-parse origin/data > {{ db_base }}
    echo "pulled origin/data@$(cut -c1-7 {{ db_base }}) into {{ db }}"

# Upload the local database to the `data` branch (what the daily Action restores)
[confirm("Push data/flatprice.db to origin/data? The daily Action and the site will use it.")]
db-push:
    #!/usr/bin/env bash
    set -euo pipefail
    git fetch -q origin data main
    # Never overwrite data the Action committed after our pull.
    if [ ! -f {{ db_base }} ] || [ "$(cat {{ db_base }})" != "$(git rev-parse origin/data)" ]; then
        echo "origin/data moved since 'just db-pull' (or never pulled): pull, redo your changes, retry." >&2
        exit 1
    fi
    # The code on main must be able to read the database (schema version).
    local_v=$(sqlite3 {{ db }} "PRAGMA user_version;")
    main_v=$(git show origin/main:flatprice/store.py | sed -n 's/^SCHEMA_VERSION = \([0-9]*\).*/\1/p')
    if [ "$local_v" -gt "$main_v" ]; then
        echo "database is schema v$local_v but origin/main only knows v$main_v: push the code first." >&2
        exit 1
    fi
    tmp=$(mktemp -d)
    trap 'git worktree remove --force "$tmp" >/dev/null 2>&1 || true; rm -rf "$tmp"' EXIT
    git worktree add -q --detach "$tmp" origin/data
    cp {{ db }} "$tmp/flatprice.db"
    cd "$tmp"
    git add flatprice.db
    if git diff --cached --quiet; then echo "no changes"; exit 0; fi
    git commit -q -m "data: $(date -u +%Y-%m-%d) (manual)"
    git push origin HEAD:data
    git rev-parse HEAD > "{{ justfile_directory() }}/{{ db_base }}"
    echo "pushed origin/data@$(git rev-parse --short HEAD)"

# Print the homegate cookies of the local browser profile (add --refresh to visit homegate first)
cookies *args:
    uv run flatprice cookies {{ args }}

# Visit homegate in a visible Chrome (solve a captcha if asked), then store its cookies in the BROWSER_COOKIES secret
[confirm("Open homegate, then upload its cookies to the BROWSER_COOKIES GitHub secret?")]
cookies-secret:
    #!/usr/bin/env bash
    set -euo pipefail
    tmp=$(mktemp); trap 'rm -f "$tmp"' EXIT
    uv run flatprice cookies --refresh > "$tmp"   # exits non-zero without results
    grep -q '"name": "datadome"' "$tmp" || { echo "no datadome cookie: secret NOT updated" >&2; exit 1; }
    gh secret set BROWSER_COOKIES < "$tmp"
    echo "BROWSER_COOKIES updated"

# Set the PROXY_URL GitHub secret (prompts for the value; use {session} for a new proxy session per run)
[confirm("Set the PROXY_URL GitHub secret?")]
proxy-secret:
    @read -r -s -p "PROXY_URL (http://user:pass@host:port): " url; echo; printf '%s' "$url" | gh secret set PROXY_URL
    @echo "PROXY_URL updated"
