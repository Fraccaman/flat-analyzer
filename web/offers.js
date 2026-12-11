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
  weightsKey: "flatprice.settings.v1",
  defaultWeights: { value: 0.55, tax: 0.25, price_drop: 0.1, market_time: 0.1 },
  components: ["value", "tax", "price_drop", "market_time"],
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
    dealNote: "Deal = effective rent (rent + your tax Δ) vs model fair rent",
    taxNote:
      "Tax Δ = your annual income + wealth tax in that municipality minus the reference one, per month. Effective rent = rent + tax Δ; verdicts and savings use it.",
    count: "{k} of {n} listings",
    lowConfidence: "Low model confidence: few comparable flats or missing size, so the fair rent is a rough estimate",
    noEstimate: "no fair rent estimate",
    atFair: "/mo at fair rent",
    likelyBelow: "Likely saving CHF {n}/mo below fair rent (CHF {y}/yr, incl. your tax Δ), shrunk for model uncertainty",
    likelyAbove: "Likely CHF {n}/mo above fair rent (CHF {y}/yr, incl. your tax Δ), shrunk for model uncertainty",
    raw: "Raw: CHF {n}/mo {dir} the fair rent point estimate",
    modelRange: "Fair rent model range: CHF {lo}–{hi}",
    pctBelow: "{p}% below fair rent",
    pctAbove: "{p}% above fair rent",
    dealTitle:
      "Effective rent (rent + your tax Δ) vs model fair rent, shrunk towards 0 by the model's uncertainty. Negative = cheaper.",
    chanceBelow: "{p} chance the rent is below the true fair rent, given the model's uncertainty",
    savingColumn: "Saving / mo",
    savingTitle:
      "Likely saving vs fair rent, CHF per month (effective rent, shrunk for model uncertainty; positive = you pay less than fair)",
    priceTitle: "Gross monthly rent; model fair rent ± its typical error below",
    placeTitle:
      "Municipality / quarter; title; then rooms, m², CHF/m², your tax Δ, days listed (and rent change), portals. More sorts in the Sort menu",
    bestSaving: "Largest monthly saving vs fair rent among non-suspicious listings with a confident estimate",
    legend: "Deal vs fair rent, shrunk for model uncertainty · bigger dot = bigger saving",
    change: "Rent change",
    history: "Rent history",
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
  weightsKey: "flatprice.settings.buy.v1",
  defaultWeights: { value: 0.45, yield: 0.2, tax: 0.15, price_drop: 0.1, market_time: 0.1 },
  components: ["value", "tax", "price_drop", "market_time", "yield"],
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
    dealNote: "Deal = price vs model fair price · yield = estimated rent × 12 / price",
    taxNote:
      "Tax Δ = your annual income + wealth tax in that municipality minus the reference one, per month. It counts through the Tax weight; verdicts compare the price with the fair price only. Owner-specific taxes (imputed rent, mortgage interest, property tax) are not modelled.",
    count: "{k} of {n} flats for sale",
    lowConfidence: "Low model confidence: few comparable flats or missing size, so the fair price is a rough estimate",
    noEstimate: "no fair price estimate",
    atFair: "at fair price",
    likelyBelow: "Likely saving CHF {n} below the fair price, shrunk for model uncertainty",
    likelyAbove: "Likely CHF {n} above the fair price, shrunk for model uncertainty",
    raw: "Raw: CHF {n} {dir} the fair price point estimate",
    modelRange: "Fair price model range: CHF {lo}–{hi}",
    pctBelow: "{p}% below fair price",
    pctAbove: "{p}% above fair price",
    dealTitle: "Price vs model fair price, shrunk towards 0 by the model's uncertainty. Negative = cheaper.",
    chanceBelow: "{p} chance the price is below the true fair price, given the model's uncertainty",
    savingColumn: "Saving",
    savingTitle: "Likely saving vs fair price, CHF (shrunk for model uncertainty; positive = you pay less than fair)",
    priceTitle: "Asking price; model fair price ± its typical error below",
    placeTitle:
      "Municipality / quarter; title; then rooms, m², CHF/m², your tax Δ, days listed (and price change), portals. More sorts in the Sort menu",
    bestSaving: "Largest saving vs fair price among non-suspicious listings with a confident estimate",
    legend: "Deal vs fair price, shrunk for model uncertainty · bigger dot = bigger saving",
    change: "Price change",
    history: "Price history",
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
