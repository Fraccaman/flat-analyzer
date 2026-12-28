# flat-price

Finds flats in Ticino with a low asking price for what they are, for rent and for sale.

Every day it scrapes homegate.ch, flatfox.ch and tutti.ch, estimates a fair price for each flat, scores the price, and publishes a map and a sortable list to GitHub Pages.

## Docs

- [Architecture](docs/architecture.md): pipeline, price history, code layout
- [Portals](docs/portals.md): how each site is scraped, duplicates, adding a portal
- [Data quality](docs/data-quality.md): detecting manipulated homegate data
- [Model and score](docs/model.md): fair price, verdicts, tax, flats for sale, estimate tab
- [Deployment](docs/deployment.md): daily GitHub Actions, proxy, production database
