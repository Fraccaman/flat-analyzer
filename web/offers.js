// Offer types: rentals (index.html, data.json) and flats for sale
// (index.html?mode=buy, data_buy.json). Mirrors flatprice/offers.py: everything
// the app shows differently per offer type lives here, so app.js asks OFFER.*
// instead of branching on the type. For sales `price` is the asking price in
// CHF, savings are one-off CHF amounts and the monthly tax delta is not added to
// the price (see score.js).
//
// `text` holds everything the pages say differently per offer type, as whole
// sentences in English: the pages pass them through t() (i18n.js), and the
// translations live with the other data labels in locales/<lang>/data.js.

const RENT = {
  id: "rent",
  buy: false,
  dataFile: "data.json",
  weightsKey: "flatprice.settings.v2",
  defaultWeights: { value: 0.9, evidence: 0.1, tax: 0, price_drop: 0, market_time: 0 },
  components: ["value", "evidence", "tax", "price_drop", "market_time"],
  priceStep: 50,
  m2Digits: 1, // CHF/m²/month
  markerSavingMax: 750, // CHF/mo saving at which a marker reaches its largest size
  text: {
    // names and units
    tab: "Rent", // page tab and overview column
    title: null, // page title (null: keep the HTML one)
    price: "Rent", // the price column / field
    per: "/mo", // unit suffix of prices and savings
    noun: "listings",
    plural: "Rentals",
    modelOn: "rentals", // "Model fitted on ..." (Estimate page)
    fair: "Fair rent", // Estimate page result
    priceColumn: "Rent / mo",
    // listings page
    savingSort: "Biggest saving (CHF/mo)",
    lowestSort: "Lowest rent",
    dealNote: "Verdict = rent vs the fair rent we estimate: a low rent, not a proven bargain. Your tax is shown apart",
    taxNote:
      "Tax Δ = your annual income + wealth tax in that municipality minus the reference one, per month. Effective rent = rent + tax Δ. Verdicts and savings compare the rent alone with the fair rent; tax counts in the score only if you raise the Tax weight.",
    count: "{k} of {n} listings",
    lowConfidence: "Low model confidence: few comparable flats or missing size, so the fair rent is a rough estimate",
    noEstimate: "no fair rent estimate",
    atFair: "/mo at fair rent",
    likelyBelow:
      "The rent is CHF {gap}/mo below the fair rent. {share}% of that is counted as likely saving (CHF {n}/mo, CHF {y}/yr): the rest is usually something the estimate cannot see.",
    likelyAbove:
      "The rent is CHF {gap}/mo above the fair rent. {share}% of that is counted as likely extra cost (CHF {n}/mo, CHF {y}/yr): the rest is usually something the estimate cannot see.",
    pctBelow: "{p}% below fair rent",
    pctAbove: "{p}% above fair rent",
    dealTitle: "Asking rent vs the fair rent we estimate for a flat like this, without tax. Negative = cheaper.",
    savingColumn: "Saving / mo",
    likelySave: "likely saving / mo",
    likelyMore: "likely extra / mo",
    savingOfGap: "/mo likely saving, of a CHF {gap} gap",
    extraOfGap: "/mo likely extra, of a CHF {gap} gap",
    priceTitle: "Gross monthly rent; the fair rent we estimate below",
    placeTitle:
      "Municipality / quarter; title; then rooms, m², CHF/m², your tax Δ, days listed (and rent change), portals. More sorts in the Sort menu",
    fewChecks: "Very low prices with at most {n} open question: the first ones to look at. Regular flats only",
    legend: "Verdict: the rent against what flats like it usually ask · bigger dot = bigger saving",
    history: "Rent history",
    change: "Rent change",
    historyLabel: "Rent history, {n} prices; arrow keys step through them",
    // market overview
    seeAll: "See the listings",
    median: "Median rent",
    medianBySize: "Median rent by size",
  },
};

const BUY = {
  ...RENT,
  id: "buy",
  buy: true,
  dataFile: "data_buy.json",
  weightsKey: "flatprice.settings.buy.v2",
  defaultWeights: { value: 0.9, evidence: 0.1, tax: 0, price_drop: 0, market_time: 0, yield: 0 },
  components: ["value", "evidence", "tax", "price_drop", "market_time", "yield"],
  priceStep: 10000,
  m2Digits: 0,
  markerSavingMax: 150000,
  text: {
    tab: "Buy",
    title: "Ticino Flat Deals · for sale",
    price: "Price",
    per: "",
    noun: "flats for sale",
    plural: "Sales",
    modelOn: "flats for sale",
    fair: "Fair sale price",
    priceColumn: "Price",
    savingSort: "Biggest saving (CHF)",
    lowestSort: "Lowest price",
    dealNote: "Verdict = price vs the fair price we estimate: a low price, not a proven bargain · yield = estimated rent including utilities × 12 / price",
    taxNote:
      "Tax Δ = your annual income + wealth tax in that municipality minus the reference one, per month. Verdicts and savings compare the price alone with the fair price; tax counts in the score only if you raise the Tax weight. Owner-specific taxes (imputed rent, mortgage interest, property tax) are not modelled.",
    count: "{k} of {n} flats for sale",
    lowConfidence: "Low model confidence: few comparable flats or missing size, so the fair price is a rough estimate",
    noEstimate: "no fair price estimate",
    atFair: "at fair price",
    likelyBelow:
      "The price is CHF {gap} below the fair price. {share}% of that is counted as likely saving (CHF {n}): the rest is usually something the estimate cannot see.",
    likelyAbove:
      "The price is CHF {gap} above the fair price. {share}% of that is counted as likely extra cost (CHF {n}): the rest is usually something the estimate cannot see.",
    pctBelow: "{p}% below fair price",
    pctAbove: "{p}% above fair price",
    dealTitle: "Asking price vs the fair price we estimate for a flat like this. Negative = cheaper.",
    savingColumn: "Saving",
    likelySave: "likely saving",
    likelyMore: "likely extra",
    savingOfGap: "likely saving, of a CHF {gap} gap",
    extraOfGap: "likely extra, of a CHF {gap} gap",
    priceTitle: "Asking price; the fair price we estimate below",
    placeTitle:
      "Municipality / quarter; title; then rooms, m², CHF/m², your tax Δ, days listed (and price change), portals. More sorts in the Sort menu",
    fewChecks: "Very low prices with at most {n} open question: the first ones to look at. Regular flats only",
    legend: "Verdict: the price against what flats like it usually ask · bigger dot = bigger saving",
    history: "Price history",
    change: "Price change",
    historyLabel: "Price history, {n} prices; arrow keys step through them",
    seeAll: "See the flats for sale",
    median: "Median price",
    medianBySize: "Median price by size",
  },
};

export const OFFERS = { rent: RENT, buy: BUY };

/** Offer type of the page: `?mode=buy` selects flats for sale. */
export const offerFromSearch = (search) => (new URLSearchParams(search).get("mode") === "buy" ? BUY : RENT);

/** Page URL of an offer type (keeps only what follows "#"). */
export const offerHref = (id, hash = "") => `./${id === "buy" ? "?mode=buy" : ""}${hash ? "#" + hash : ""}`;

/** Page of one flat (flatprice/site/flat_pages.py writes it), relative to the site root. */
export const flatHref = (id, key) => `flat/${id}/${encodeURIComponent(String(key).replace(/[^A-Za-z0-9_-]+/g, "-"))}.html`;
