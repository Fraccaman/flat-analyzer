// Italian: Labels defined by the data modules: offers.js (per-offer texts), deal.js (verdicts,
// listing kinds), insights-stats.js (size / distance bands, premiums), theme names, tax filing.
// English text -> Italian; keep {placeholders} and <b> tags. See web/i18n.js.

export default {
  "Rent": "Affitto",
  "Buy": "Acquisto",
  "Ticino Flat Deals · for sale": "Ticino Flat Deals · in vendita",
  "auto": "auto",
  "light": "chiaro",
  "dark": "scuro",
  "Largest monthly saving vs fair rent among non-suspicious listings with a confident estimate":
    "Massimo risparmio mensile rispetto all'affitto equo tra gli annunci non sospetti con una stima affidabile",
  "Largest saving vs fair price among non-suspicious listings with a confident estimate":
    "Massimo risparmio rispetto al prezzo equo tra gli annunci non sospetti con una stima affidabile",
  "/mo": "/mese",
  "Price": "Prezzo",
  "listings": "annunci",
  "flats for sale": "appartamenti in vendita",
  "rentals": "affitti",
  "Biggest saving (CHF/mo)": "Risparmio maggiore (CHF/mese)",
  "Biggest saving (CHF)": "Risparmio maggiore (CHF)",
  "Lowest rent": "Affitto più basso",
  "Lowest price": "Prezzo più basso",
  "Deal = effective rent (rent + your tax Δ) vs model fair rent":
    "Affare = affitto effettivo (affitto + tuo Δ imposte) rispetto all'affitto equo del modello",
  "Deal = price vs model fair price · yield = estimated rent × 12 / price":
    "Affare = prezzo rispetto al prezzo equo del modello · rendimento = affitto stimato × 12 / prezzo",
  "Tax Δ = your annual income + wealth tax in that municipality minus the reference one, per month. Effective rent = rent + tax Δ; verdicts and savings use it.":
    "Δ imposte = le tue imposte annue su reddito e sostanza in quel comune meno quelle nel comune di riferimento, al mese. Affitto effettivo = affitto + Δ imposte; giudizi e risparmi lo usano.",
  "Tax Δ = your annual income + wealth tax in that municipality minus the reference one, per month. It counts through the Tax weight; verdicts compare the price with the fair price only. Owner-specific taxes (imputed rent, mortgage interest, property tax) are not modelled.":
    "Δ imposte = le tue imposte annue su reddito e sostanza in quel comune meno quelle nel comune di riferimento, al mese. Conta tramite il peso Imposte; i giudizi confrontano solo il prezzo con il prezzo equo. Le imposte dei proprietari (valore locativo, interessi ipotecari, imposta immobiliare) non sono considerate.",
  "verdict|Great deal": "Ottimo affare",
  "verdict|Good deal": "Buon affare",
  "verdict|Fair price": "Prezzo in linea",
  "verdict|Pricey": "Caro",
  "verdict|Overpriced": "Troppo caro",
  "verdict|Great": "Ottimo",
  "verdict|Good": "Buono",
  "verdict|Fair": "In linea",
  "verdict|Over": "Troppo caro",
  "Deal vs fair rent, shrunk for model uncertainty · bigger dot = bigger saving":
    "Affare rispetto all'affitto equo, corretto per l'incertezza del modello · punto più grande = risparmio maggiore",
  "Deal vs fair price, shrunk for model uncertainty · bigger dot = bigger saving":
    "Affare rispetto al prezzo equo, corretto per l'incertezza del modello · punto più grande = risparmio maggiore",
  "Takeover": "Subentro",
  "Lease takeover (subentro): the current tenant looks for a successor. Not used to train the model.":
    "Subentro nel contratto: l'inquilino attuale cerca chi gli subentri. Non usato per addestrare il modello.",
  "Short-term": "Breve durata",
  "Temporary / short-stay rental, usually priced differently. Not used to train the model.":
    "Affitto temporaneo o di breve durata, di solito con prezzi diversi. Non usato per addestrare il modello.",
  "Room": "Camera",
  "A room in a shared flat, priced per room. Not used to train the model.":
    "Una camera in un appartamento condiviso, con prezzo per camera. Non usato per addestrare il modello.",
  "Italy": "Italia",
  "The ad places the flat in Italy (listed under a Swiss town). Not used to train the model.":
    "L'annuncio colloca l'appartamento in Italia (pubblicato sotto un comune svizzero). Non usato per addestrare il modello.",
  "Encumbered": "Vincolato",
  "Bare ownership, usufruct, life annuity or auction: not a plain sale. Not used to train the model.":
    "Nuda proprietà, usufrutto, vitalizio o asta: non una vendita normale. Non usato per addestrare il modello.",
  "Furnished": "Arredato",
  "single": "singolo",
  "married": "coniugati",
  "{k} of {n} listings": "{k} di {n} annunci",
  "{k} of {n} flats for sale": "{k} di {n} appartamenti in vendita",
  "Effective rent (rent + your tax Δ) vs model fair rent, shrunk towards 0 by the model's uncertainty. Negative = cheaper.":
    "Affitto effettivo (affitto + tuo Δ imposte) rispetto all'affitto equo del modello, ridotto verso 0 secondo l'incertezza del modello. Negativo = più conveniente.",
  "Price vs model fair price, shrunk towards 0 by the model's uncertainty. Negative = cheaper.":
    "Prezzo rispetto al prezzo equo del modello, ridotto verso 0 secondo l'incertezza del modello. Negativo = più conveniente.",
  "{p} chance the rent is below the true fair rent, given the model's uncertainty":
    "{p} di probabilità che l'affitto sia sotto l'affitto equo reale, data l'incertezza del modello",
  "{p} chance the price is below the true fair price, given the model's uncertainty":
    "{p} di probabilità che il prezzo sia sotto il prezzo equo reale, data l'incertezza del modello",
  "Saving / mo": "Risparmio / mese",
  "Saving": "Risparmio",
  "Likely saving vs fair rent, CHF per month (effective rent, shrunk for model uncertainty; positive = you pay less than fair)":
    "Risparmio probabile rispetto all'affitto equo, CHF al mese (affitto effettivo, corretto per l'incertezza del modello; positivo = paghi meno dell'equo)",
  "Likely saving vs fair price, CHF (shrunk for model uncertainty; positive = you pay less than fair)":
    "Risparmio probabile rispetto al prezzo equo, CHF (corretto per l'incertezza del modello; positivo = paghi meno dell'equo)",
  "Gross monthly rent; model fair rent ± its typical error below":
    "Affitto mensile lordo; sotto, l'affitto equo del modello ± il suo errore tipico",
  "Asking price; model fair price ± its typical error below":
    "Prezzo richiesto; sotto, il prezzo equo del modello ± il suo errore tipico",
  "Municipality / quarter; title; then rooms, m², CHF/m², your tax Δ, days listed (and rent change), portals. More sorts in the Sort menu":
    "Comune / quartiere; titolo; poi locali, m², CHF/m², tuo Δ imposte, giorni online (e variazione dell'affitto), portali. Altri ordinamenti nel menu Ordina",
  "Municipality / quarter; title; then rooms, m², CHF/m², your tax Δ, days listed (and price change), portals. More sorts in the Sort menu":
    "Comune / quartiere; titolo; poi locali, m², CHF/m², tuo Δ imposte, giorni online (e variazione del prezzo), portali. Altri ordinamenti nel menu Ordina",
  "no fair rent estimate": "nessuna stima dell'affitto equo",
  "no fair price estimate": "nessuna stima del prezzo equo",
  "/mo at fair rent": "/mese, pari all'affitto equo",
  "at fair price": "pari al prezzo equo",
  "Likely saving CHF {n} below the fair price, shrunk for model uncertainty":
    "Risparmio probabile di CHF {n} sotto il prezzo equo, corretto per l'incertezza del modello",
  "Likely CHF {n} above the fair price, shrunk for model uncertainty":
    "Probabilmente CHF {n} sopra il prezzo equo, corretto per l'incertezza del modello",
  "Likely saving CHF {n}/mo below fair rent (CHF {y}/yr, incl. your tax Δ), shrunk for model uncertainty":
    "Risparmio probabile di CHF {n}/mese sotto l'affitto equo (CHF {y}/anno, incluso il tuo Δ imposte), corretto per l'incertezza del modello",
  "Likely CHF {n}/mo above fair rent (CHF {y}/yr, incl. your tax Δ), shrunk for model uncertainty":
    "Probabilmente CHF {n}/mese sopra l'affitto equo (CHF {y}/anno, incluso il tuo Δ imposte), corretto per l'incertezza del modello",
  "Raw: CHF {n}/mo {dir} the fair rent point estimate":
    "Grezzo: CHF {n}/mese {dir} la stima puntuale dell'affitto equo",
  "Raw: CHF {n} {dir} the fair price point estimate": "Grezzo: CHF {n} {dir} la stima puntuale del prezzo equo",
  "Fair rent model range: CHF {lo}–{hi}": "Forbice del modello per l'affitto equo: CHF {lo}–{hi}",
  "Fair price model range: CHF {lo}–{hi}": "Forbice del modello per il prezzo equo: CHF {lo}–{hi}",
  "{p}% below fair rent": "{p}% sotto l'affitto equo",
  "{p}% above fair rent": "{p}% sopra l'affitto equo",
  "{p}% below fair price": "{p}% sotto il prezzo equo",
  "{p}% above fair price": "{p}% sopra il prezzo equo",
  "Low model confidence: few comparable flats or missing size, so the fair rent is a rough estimate":
    "Bassa affidabilità del modello: pochi appartamenti comparabili o superficie mancante, quindi l'affitto equo è una stima approssimativa",
  "Low model confidence: few comparable flats or missing size, so the fair price is a rough estimate":
    "Bassa affidabilità del modello: pochi appartamenti comparabili o superficie mancante, quindi il prezzo equo è una stima approssimativa",
  "Rent change": "Variazione dell'affitto",
  "Price change": "Variazione del prezzo",
  "Rent history": "Storico dell'affitto",
  "Price history": "Storico del prezzo",
  "Rent history, {n} prices; arrow keys step through them":
    "Storico dell'affitto, {n} prezzi; scorrili con i tasti freccia",
  "Price history, {n} prices; arrow keys step through them":
    "Storico del prezzo, {n} prezzi; scorrili con i tasti freccia",
  "Balcony": "Balcone",
  "Elevator": "Ascensore",
  "Lake view": "Vista lago",
  "Garden": "Giardino",
  "Fair rent": "Affitto equo",
  "Fair sale price": "Prezzo di vendita equo",
  "Median price": "Prezzo mediano",
  "Median rent": "Affitto mediano",
  "See the listings": "Vedi gli annunci",
  "See the flats for sale": "Vedi gli appartamenti in vendita",
  "Median rent by size": "Affitto mediano per dimensione",
  "Median price by size": "Prezzo mediano per dimensione",
  "1–1.5 rooms": "1–1,5 locali",
  "2–2.5 rooms": "2–2,5 locali",
  "3–3.5 rooms": "3–3,5 locali",
  "4–4.5 rooms": "4–4,5 locali",
  "5+ rooms": "5+ locali",
  "Sales": "Vendite",
  "Rentals": "Affitti",
  "Rent / mo": "Affitto / mese",
  "On the lake vs 1 km inland": "In riva al lago vs 1 km all'interno",
  "Built 2015+ vs 1970–99": "Costruito dal 2015 vs 1970–99",
  "High floor": "Piano alto",
  "Parking": "Parcheggio",
  "Terrace / attic": "Terrazza / attico",
  "< 300 m": "< 300 m",
  "300 m – 1 km": "300 m – 1 km",
  "1 – 2 km": "1 – 2 km",
  "2 km +": "2 km +",
  "< 1 km": "< 1 km",
  "2 – 4 km": "2 – 4 km",
  "4 km +": "4 km +",
};
