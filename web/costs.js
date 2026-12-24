// What a flat costs beyond its price: the usual Swiss rules of thumb, as plain numbers.
// No DOM; the flat page (flat-page.js) shows them and says which assumptions they rest on.

/** Rent: the deposit is capped by law; "a third of the income" is what most landlords ask. */
export const RENT_RULES = { depositMonths: 3, incomeShare: 1 / 3 };
/**
 * Purchase, the banks' affordability test: 20% own funds, costs counted at 5% interest and
 * 1% upkeep, the mortgage paid down from 80% to 65% of the price in 15 years, all of it
 * within a third of the gross income.
 */
export const BUY_RULES = { ownFunds: 0.2, interest: 0.05, upkeep: 0.01, paidDownTo: 0.65, years: 15, incomeShare: 1 / 3 };

export function rentCosts(rent, r = RENT_RULES) {
  return { year: rent * 12, deposit: rent * r.depositMonths, income: (rent * 12) / r.incomeShare };
}

export function buyCosts(price, r = BUY_RULES) {
  const mortgage = price * (1 - r.ownFunds);
  const paydown = Math.max(0, mortgage - price * r.paidDownTo) / r.years;
  const year = mortgage * r.interest + price * r.upkeep + paydown;
  return { ownFunds: price * r.ownFunds, mortgage, month: year / 12, income: year / r.incomeShare };
}
