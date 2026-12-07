// Offer types: rentals (index.html, data.json) and flats for sale
// (index.html?mode=buy, data_buy.json). Mirrors flatprice/offers.py: everything
// the app shows differently per offer type lives here, so app.js asks OFFER.*
// instead of branching on the type. For sales `price` is the asking price in
// CHF, savings are one-off CHF amounts and the monthly tax delta is not added to
// the price (see score.js).

const RENT = {
  id: "rent",
  buy: false,
  dataFile: "data.json",
  weightsKey: "flatprice.settings.v1",
  defaultWeights: { value: 0.55, tax: 0.25, price_drop: 0.1, market_time: 0.1 },
  components: ["value", "tax", "price_drop", "market_time"],
  title: null,
  priceLabel: "Rent",
  fairLabel: "fair rent",
  per: "/mo", // unit suffix of prices and savings
  noun: "listings",
  priceStep: 50,
  m2Digits: 1, // CHF/m²/month
  markerSavingMax: 750, // CHF/mo saving at which a marker reaches its largest size
  savingSort: "Biggest saving (CHF/mo)",
  lowestSort: "Lowest rent",
  dealNote: "Deal = effective rent (rent + your tax Δ) vs model fair rent",
  taxNote:
    "Tax Δ = your annual income + wealth tax in that municipality minus the reference one, per month. Effective rent = rent + tax Δ; verdicts and savings use it.",
};

const BUY = {
  ...RENT,
  id: "buy",
  buy: true,
  dataFile: "data_buy.json",
  weightsKey: "flatprice.settings.buy.v1",
  defaultWeights: { value: 0.45, yield: 0.2, tax: 0.15, price_drop: 0.1, market_time: 0.1 },
  components: ["value", "tax", "price_drop", "market_time", "yield"],
  title: "Ticino Flat Deals · for sale",
  priceLabel: "Price",
  fairLabel: "fair price",
  per: "",
  noun: "flats for sale",
  priceStep: 10000,
  m2Digits: 0,
  markerSavingMax: 150000,
  savingSort: "Biggest saving (CHF)",
  lowestSort: "Lowest price",
  dealNote: "Deal = price vs model fair price · yield = estimated rent × 12 / price",
  taxNote:
    "Tax Δ = your annual income + wealth tax in that municipality minus the reference one, per month. It counts through the Tax weight; verdicts compare the price with the fair price only. Owner-specific taxes (imputed rent, mortgage interest, property tax) are not modelled.",
};

export const OFFERS = { rent: RENT, buy: BUY };

/** Offer type of the page: `?mode=buy` selects flats for sale. */
export const offerFromSearch = (search) => (new URLSearchParams(search).get("mode") === "buy" ? BUY : RENT);

/** Page URL of an offer type (keeps only what follows "#"). */
export const offerHref = (id, hash = "") => `./${id === "buy" ? "?mode=buy" : ""}${hash ? "#" + hash : ""}`;
