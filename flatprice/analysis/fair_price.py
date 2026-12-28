"""Fair-price model: what a flat like this one is usually advertised for, out-of-fold.

Linear model (ridge regression on log(price), one per offer type). With m2:

  log(price) ~ 1 + L + size hinges (< 50, > 110, > 160 m2) + log(rooms) + studio
               + clip(dist_center_km, 0, 8) + D
               + furnished + balcony + parking + elevator
               + title / floor flags: lake, terrace or attic, renovated or new, garden,
                 ground floor, high floor (>= 4 or attic)
               + utilities-known flag (net and gross both given)
               + advertiser's words: luxury, lakefront, pool
               + year_built bucket dummies (baseline "unknown")
               + one dummy per area (see model_places; areas with < MIN_AREA_LISTINGS
                 pooled into "other")
               + L x D + L x lake
  L = log(m2 / 80), D = log1p(clip(dist_lake_km, 0, 3))

Because size is centred on SIZE_REF, a flag's coefficient is its effect on the log
price of an 80 m2 flat. Dummies, hinges and interactions get the ridge penalty
DUMMY_LAMBDA (a flag seen on few flats stays near 0); size, rooms and distances are
practically unpenalised. The title's language is deliberately not a feature: it
predicts the asking price a little, but says nothing about the flat.

Rows without m2 ("low" confidence) use the same formula without the size terms and
with plain rooms, fit on all rows with rooms; for rentals with Huber weights.

Sales with m2: the average of the linear model and a small gradient boosting
(flatprice.analysis.boost). For rentals the trees gain nothing once whole projects
are held out. All choices are checked by scripts/eval_model.py.

Honesty: every listing's estimate is OUT-OF-FOLD (5-fold CV, ads of one flat kept in the
same fold), so deal_pct is not the optimistic in-sample residual. It is the average over
CV_SPLITS fixed fold splits: with a single one, another seed changed the verdict of one
listing in ten. Listings that are not regular flats (listing_kind, from the title) are
excluded from training; they still get a price from the model fit on regular flats.

Evidence that does not enter fair_price, for the reader to judge a deal by:

- Comparables: the up-to-COMPS_K nearest regular listings in a scaled space (lat/lon
  in km, log m2 / rooms) within COMPS_MAX_DIST, without other ads of the same flat and
  provisionally suspicious rows. Each price is moved to this flat's size with the
  model's average size slope; comps_price is their median, comps_spread their sd.
  Blended into the estimate they do not measurably lower the current model's CV error.
- fair_price_no_size: the no-m2 model's estimate for a flat with m2. A deal that
  vanishes here rests on the advertised living space being right.
- fair_price_plain_words: the estimate without the luxury / lakefront / pool words. A
  deal that vanishes here rests on the advertiser's adjectives.
- building_n, building_dev_log: how far other flats within BUILDING_KM are from their own
  fair prices (mean out-of-fold log deviation, clipped at BUILDING_CLIP). Flats in one
  building share about half of their deviation, so a cheap flat in a cheap building is
  often the building's quality and not a bargain.

Uncertainty: a CV residual r = ln(price) - ln(fair) mixes the flat's own deviation
from its market value (a real deal or overprice, variance tau2) with the error of the
estimate (sigma^2: condition, view, building, everything the ad data does not show).
The prices alone cannot tell the two apart. Two methods that use the same data miss
the same things, so comparing them does not help either. We therefore state an
assumption: DEAL_SHARE of the CV error of flats with m2 is the flat's own,

    price_sigma^2 = CV MSE of the row's class * margin^2
    tau2          = DEAL_SHARE * min(price_sigma^2, CV MSE of the flats with m2)
    sigma^2       = price_sigma^2 - tau2                 (floored at SIGMA_FLOOR^2)

so whatever a listing errs more than usual counts as error, not as a larger deal.
DEAL_SHARE = 0.5 comes from pairs of similar flats in one building; the plausible range
is 0.3 to 0.7. price_sigma_log, the typical distance between asking price and fair price,
does not depend on it.

Margin (rentals): expensive flats, and ads that do not say whether utilities are
included, stray further from their estimate. With one error for all, the 80% range held
62% of the dearest fifth of the rentals and 88% of the cheapest, so the dear ones got
too many extreme verdicts. `fit_margin` fits the squared error to the fair price and the
utilities flag, never to the asking price. For sales no such pattern was found: margin = 1.

The same model prices flats for sale (offer_type "buy", price = asking
price in CHF; see flatprice.analysis.pipeline). Rows with ``_predict_only``
(no price of their own) never train or serve as comparables but get an
estimate: the pipeline uses this to estimate the rent of flats for sale from
the rent model.

Rows with ``_train_only`` (recently delisted listings, see
flatprice.analysis.pipeline) train the model and serve as comparables but are
left out of the CV metrics, so sigma / tau2 / r2 describe the published rows.

If fewer than `min_listings` rows are usable, fair price falls back to medians
(median CHF/m2 per area * m2, else median CHF/room * rooms), sigma = DEFAULT_SIGMA.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd

from flatprice.analysis import boost
from flatprice.offers import RENT

MIN_AREA_LISTINGS = 5
DIST_CLIP = (0.0, 8.0)
LAKE_CLIP = (0.0, 3.0)
SIZE_REF = 80.0  # m2 at which log_m2 is 0
SIZE_KNOTS = {"size_lt50": 50.0, "size_gt110": 110.0, "size_gt160": 160.0}  # m2 where the size slope may change
STUDIO_ROOMS = 2.0  # fewer rooms than this
RIDGE_LAMBDA = 1e-3
DUMMY_LAMBDA = 10.0
HUBER_C = 1.345
CV_FOLDS = 5
CV_SEED = 20261120
CV_SPLITS = 5  # fold splits the out-of-fold estimates are averaged over
COMPS_K = 8
COMPS_MIN = 3
COMPS_MAX_DIST = 2.0
COMPS_SCALE = {"km": 1.0, "log_m2": 0.2, "rooms": 1.0}  # one unit of comps distance
BUILDING_KM = 0.025
BUILDING_CLIP = 0.5
KX = math.cos(math.radians(46.0)) * 111.32  # km per degree of longitude around 46°N
KY = 110.95  # km per degree of latitude
DEAL_SHARE = 0.5  # share of the CV error (flats with m2) that is the flat's own deviation
SIGMA_FLOOR = 0.05
DEFAULT_SIGMA = 0.40
MARGIN_LAMBDA = 8.0  # ridge penalty on the standardised inputs of fit_margin
MARGIN_CLIP = (0.6, 2.0)
SCAM_DEAL_PCT = -40.0
SALE_SCAM_DEAL_PCT = -65.0  # a sale this far below fair is a data error or a scam at any price
NO_COORDS_SCAM_DEAL_PCT = -30.0
YEAR_BUCKETS = ["<1970", "1970-1999", "2000-2014", "2015+"]  # baseline: "unknown"
PLACE_COLS = ["latitude", "longitude", "dist_center_km", "dist_lake_km"]
# Val Colla belongs to Lugano but lies 11-13 km from the centre; the next quarter ends at 7.5 km.
# Too few flats are advertised there to learn its prices.
VALCOLLA = r"insone|valcolla|val colla|\bbogno\b|piandera|maglio di colla|cimadera|certara|scareglia"
REMOTE_KM = 9.0
# Places in Lugano an ad without an address may name (later entries win). The names are the
# model areas of flatprice.geo, plus the outskirts, which have no area of their own.
LUGANO_PLACES = {
    "Centro": r"\bcentro\b|centralissim|cuore di lugano|zentrum|city center|via nassa|piazza riforma|parco ciani",
    "Lugano outskirts": r"cadro|davesco|soragno|sonvico|villa luganese|\bdino\b|"
                        r"pazzallo|noranco|pambio|barbengo|figino|carona|carabbia|cadepiano|" + VALCOLLA,
    "Castagnola / Brè": r"castagnola|ruvigliana|aldesago|albonago|cureggia|gandria|\bbr[eèé]\b(?! e )",
    "Breganzona": r"breganzona",
    "Loreto": r"loret+o",
    "Besso": r"\bbesso\b",
    "Molino Nuovo": r"molino nuovo",
    "Cassarate": r"cassarate",
    "Pregassona": r"pregassona",
    "Viganello": r"viganello",
}
NO_ADDRESS = "Lugano, no address"

# Listing kinds (title regex, lower-cased), later ones win (see listing_kind):
# "not_flat" (rentals: office, desk, salon cabin, parking), "wanted" (someone looking for a
# flat), "short_term", "takeover", "room" (a room in a shared flat, priced per room);
# sales: "building" (a house, block or portfolio), "encumbered" (bare ownership,
# usufruct, life annuity, auctions); "abroad" for both offer types.
TAKEOVER_RE = r"subentr|nachmieter|nachfolgemieter|take ?over"
SHORT_TERM_RE = (
    r"temporane|breve periodo|affitt[oi] brev|short[- ]?term|short stays?|\bbefristet|kurzzeit|"
    r"settiman|weekly|flexible rental|ferienwohnung|vacanz|holiday|tempor[aä]r|monthly rent|"
    r"\b(?:per|max\.?|massimo|maximum|maximal) \d{1,2} ?(?:mes[ei]|months?|monate?)\b|"
    r"\b(?:minimo|min\.?|minimum|from|ab) (?:1|un) ?(?:mese|months?|monat)\b|"
    r"\bsub-?affitt|\bsub-?let|untermiete"
)
# Title feature flags (Italian / German / English).
LAKE_RE = r"vista lago|\blago\b|seeblick|seesicht|lake ?view|\blake\b|am see\b|vom see\b"
TERRACE_RE = r"terrazz|terrace|terrasse|attico|attica|penthouse|attika|dachwohnung"
ATTIC_RE = r"attico|attica|penthouse|attika|dachwohnung"
RENOVATED_RE = (
    r"ristrutturat|rinnovat|\bnuov[oai]\b|nuovissim|nuova costruzione|\bnew\b|neubau|renoviert|"
    r"renovated|saniert|erstbezug"
)
ENCUMBERED_RE = (
    r"nuda propriet|usufrutt|vitalizi|diritto di abitazione|all'asta|\basta\b|incanto|"
    r"nutzniess|wohnrecht|versteiger|leibrente|bare ownership|usufruct|auction"
)
GARDEN_RE = r"giardin|garten|garden"
ROOM_RE = (
    r"^\W*(?:stanza|camera|zimmer|room)\b|\b(?:stanza|camera) (?:singola|doppia|arredata|ammobiliata|in affitto|"
    r"in appartamento|in condivisione|per studente)|affit+\w* (?:una )?(?:stanza|camera)\b|posti? letto|"
    r"condivisione|appartamento condiviso|coinquilin|\bwg\b|wg-zimmer|zimmer in (?:einer )?wg|"
    r"shared (?:flat|apartment)|room (?:for rent|in a)|flatshare"
)
# Only when the title has no other kind: "camere" also means bedrooms.
ROOMS_LET_RE = (
    r"^\W*camere\b|(?<!\d )\bcamere (?:in (?:affitto|casa|appartamento)|singole|doppie)|\bstanz[ae] per\b|"
    r"\bcamera a (?:lugano|paradiso|massagno)|condivis[oa]\b|\bshared\b|\b(?:student|furnished|single) room\b"
)
WANTED_RE = (
    r"\bcerc(?:o|a|hiamo|asi)\b(?!.*(?:subentr|inquilin|nachmiet|acquirent|\bper (?:il|la|questo|appartament)))"
    r"(?=.*(?:appartament|\bcasa\b|local[ei]|\bin affitto|affittare|\d[.,]5)| a\b)|"
    r"\bwohnung gesucht\b|\bsuche\b.*wohnung|\blooking for an?\b.*(?:flat|apartment|room)"
)
FLAT_WORD_RE = (
    r"appartament|\bapp?t?\.|wohnung|monolocale|bilocale|trilocale|attico|mansarda|\bloft\b|duplex|penthouse|"
    r"apartment|\bflat\b|\bstudio\b(?! (?:medico|legale|professional|creativo|a giornata|per professionisti))|"
    r"\d[.,]5|½|\d ?locali"
)
NOT_FLAT_RE = (
    r"\buffici?o?\b|\boffice\b|\bbüro|co-?working|scrivani|\bpostazion[ei]\b|\bcabina\b(?! armadio)|"
    r"\bstudio (?:medico|legale|professional|a giornata|per professionisti)|"
    r"\bsalone\b.{0,20}(?:parrucchier|estetic|bellezza)|\bnegozio\b|\bmagazzino\b|\blaboratorio\b|"
    r"^\W*(?:affitt\w+ )?(?:locale hobby|deposito)\b|\bspazio (?:commerciale|seminterrato)|local[ei] commercial|gewerbe|"
    r"\bautorimessa\b|\bbox auto\b|parkplatz|einstellhalle|"
    r"^\W*(?:affitt\w+ )?(?:posteggi[oa]?|parcheggi[oa]?|post[oi] auto|garage|parking)\b"
)
BUILDING_RE = r"^\W*stabile (?:di|a|con)\b|casa indipendente|\bin blocco\b|portafoglio|renditeliegenschaft|pacchetto azionario"
# "abroad": the title or street names a place in Italy (agencies near the border list Italian
# flats under Lugano) or the Emirates; the locality or a postcode that is not Swiss tells too.
ABROAD_RE = (
    r"\bital(?:ia|y|ien|ie)\b|\((?:va|co)\)|\bluino\b|cunardo|intelvi|porlezza|campione d.italia|"
    r"porto ceresio|lavena|\bvarese\b|valsolda|marchirolo|\blanzo\b|cuasso|brusimpiano|"
    r"maccagno|ghirla|valganna|\bclaino\b|\bosteno\b|menaggio|\bcomo\b|\bdubai\b|\bemirat"
)
# A view of Italy or its border nearby does not put the flat there.
NEAR_ABROAD_RE = (
    r"(?:vista|blick|view|sul?|auf)\b[^|,;]{0,25}?campione d.italia|"
    r"(?:vicin[oa]|confine|frontiera|minuti|nahe|near|close to|grenze)\b[^|,;]{0,25}?"
    r"(?:\bital(?:ia|y|ien|ie)\b|campione d.italia|\bcomo\b|\bvarese\b|porlezza|\bluino\b)"
)
# Advertiser's words that carry a price: quality claims, the lakefront, a pool.
LUXURY_RE = (
    r"luss|luxur|luxus|prestig|esclusiv|exklusiv|exclusive|di pregio|signoril|gehoben|alto standing|"
    r"high.?end|haut.? standing|raffinat|finiture|traumhaft|charme|domotic"
)
LAKEFRONT_RE = (
    r"prima fila|riva (?:al |del )?lago|fronte (?:al )?lago|frontelago|direttamente (?:a|sul) lago|"
    r"lungolago|lakefront|am see\b|erste reihe"
)
LAKEFRONT_STREET_RE = r"lungolago|riva (?:paradiso|vela|(?:antonio |a\. ?)?caccia)"
POOL_RE = r"piscin|\bpool|whirlpool|\bspa\b|wellness|schwimmbad"
GROUND_RE = r"piano terra|pianterreno|erdgeschoss|ground floor"
ATTIC_CATEGORIES = {"ATTIC_FLAT", "ROOF_FLAT", "TERRACE_FLAT"}
HIGH_FLOOR = 4

BASE_FLAGS = [("is_furnished", "furnished"), ("has_balcony", "balcony"),
              ("has_parking", "parking"), ("has_elevator", "elevator")]
WORD_FLAGS = ["f_luxury", "f_lakefront", "f_pool"]
NEW_FLAGS = ["f_lake_view", "f_terrace", "f_renovated", "f_garden", "f_ground", "f_high", "f_utilities", *WORD_FLAGS]


@dataclass(frozen=True)
class ModelSpec:
    """Model configuration; `spec_for` gives the shipped one, scripts/eval_model.py varies it."""

    boost_weight: float = 0.0  # weight of the boosted trees next to the linear model (rows with m2)
    robust_no_m2: bool = False  # Huber weights in the no-m2 model
    words: bool = True  # luxury / lakefront / pool flags
    interactions: bool = True  # size x lake distance, size x lake view
    row_margin: bool = False  # error of the estimate per listing (fit_margin), else one per class


def spec_for(offer_type: str) -> ModelSpec:
    return ModelSpec(boost_weight=0.5) if offer_type == "buy" else ModelSpec(robust_no_m2=True, row_margin=True)


def year_bucket(y) -> str:
    if y is None or pd.isna(y) or y < 1800 or y > 2100:
        return "unknown"
    if y < 1970:
        return "<1970"
    if y < 2000:
        return "1970-1999"
    if y < 2015:
        return "2000-2014"
    return "2015+"


def _text(df: pd.DataFrame, col: str) -> pd.Series:
    """Text column, trimmed and in lower case; "" where it is missing."""
    if col not in df.columns:
        return pd.Series("", index=df.index)
    return df[col].fillna("").astype(str).str.strip().str.lower()


def _title(df: pd.DataFrame) -> pd.Series:
    # "Molino Nuovo" is a Lugano quarter, not a "new" flat
    return _text(df, "title").str.replace("molino nuovo", "molino", regex=False)


def _categories(df: pd.DataFrame) -> pd.Series:
    """The portal's categories of each ad, as a set."""
    if "categories" not in df.columns:
        return pd.Series([set() for _ in range(len(df))], index=df.index, dtype=object)
    return df["categories"].map(lambda c: set(c) if isinstance(c, (list, tuple, set)) else set())


def listing_kind(df: pd.DataFrame) -> pd.Series:
    """What an ad offers; only "regular" ads are ordinary flats at an ordinary price.

    Rentals: "takeover" (lease takeover ad), "short_term" (temporary / furnished
    stays, sublets), "room" (a room in a shared flat), "wanted" (a tenant's ad: the price
    is their budget) and "not_flat" (office, desk, salon cabin, parking;
    "Appartamento/ufficio" is a flat). Sales: "encumbered" (bare ownership /
    usufruct / auction) and "building" (house, block, portfolio). Both: "wanted"
    and "abroad" (Italy, Dubai or a postcode that is not Swiss). Rows without
    ``offer_type`` count as rentals.

    Besides the title, a "TAKEOVER" category marks a takeover (set by adapters
    that read it from the ad text, e.g. tutti) and "SINGLE_ROOM" a room, unless
    the ad is a short-term let or a takeover of a whole flat."""
    t = _title(df)

    def says(pattern: str) -> pd.Series:
        return t.str.contains(pattern, regex=True)

    cats = _categories(df)

    def has_cat(name: str) -> pd.Series:
        return cats.map(lambda c: name in c).astype(bool)

    sale = (df["offer_type"].fillna("rent") == "buy") if "offer_type" in df.columns \
        else pd.Series(False, index=df.index)
    kind = pd.Series("regular", index=df.index, dtype=object)
    kind[says(NOT_FLAT_RE) & ~says(FLAT_WORD_RE)] = "not_flat"
    kind[says(WANTED_RE)] = "wanted"
    kind[~sale & (kind == "regular") & (has_cat("SINGLE_ROOM") | says(ROOMS_LET_RE))] = "room"
    lettable = ~sale & (kind != "not_flat")  # an office stays one, sublet or taken over
    kind[lettable & says(SHORT_TERM_RE)] = "short_term"
    kind[lettable & (says(TAKEOVER_RE) | has_cat("TAKEOVER"))] = "takeover"
    kind[~sale & says(ROOM_RE)] = "room"
    kind[sale & says(BUILDING_RE)] = "building"
    kind[sale & says(ENCUMBERED_RE)] = "encumbered"
    postcode = _text(df, "postal_code")
    foreign = (postcode != "") & ~postcode.str.fullmatch(r"(?:ch-?\s?)?[1-9]\d{3}")
    kind[t.str.replace(NEAR_ABROAD_RE, " ", regex=True).str.contains(ABROAD_RE, regex=True) | foreign
         | _text(df, "street").str.contains(ABROAD_RE, regex=True)
         | _text(df, "locality").str.contains(ABROAD_RE, regex=True)] = "abroad"
    return kind


def _ensure_cols(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    defaults = {
        "living_space_m2": np.nan, "rooms": np.nan, "dist_center_km": np.nan, "dist_lake_km": np.nan,
        "year_built": np.nan, "latitude": np.nan, "longitude": np.nan, "area": None, "floor": np.nan,
        "price_net": np.nan,
    }
    for c, v in defaults.items():
        if c not in df.columns:
            df[c] = v
    for c in ["living_space_m2", "rooms", "dist_center_km", "dist_lake_km", "year_built", "latitude",
              "longitude", "floor", "price_net", "price"]:
        df[c] = pd.to_numeric(df[c], errors="coerce").astype(float)
    for c, _ in BASE_FLAGS:
        if c not in df.columns:
            df[c] = False
        df[c] = df[c].fillna(False).astype(bool)
    if "chf_per_m2" not in df.columns:
        df["chf_per_m2"] = df["price"] / df["living_space_m2"]
    return df


def add_features(df: pd.DataFrame) -> pd.DataFrame:
    """Add listing_kind and the f_* model flags (expects _ensure_cols output)."""
    df = df.copy()
    t = _title(df)
    attic_cat = _categories(df).map(lambda c: bool(ATTIC_CATEGORIES & c)).astype(bool)
    floor = df["floor"]
    df["listing_kind"] = listing_kind(df)
    df["f_lake_view"] = t.str.contains(LAKE_RE, regex=True)
    df["f_terrace"] = t.str.contains(TERRACE_RE, regex=True)
    df["f_renovated"] = t.str.contains(RENOVATED_RE, regex=True)
    df["f_garden"] = t.str.contains(GARDEN_RE, regex=True)
    df["f_luxury"] = t.str.contains(LUXURY_RE, regex=True)
    df["f_lakefront"] = t.str.contains(LAKEFRONT_RE, regex=True) | _lakefront_street(df)
    df["f_pool"] = t.str.contains(POOL_RE, regex=True)
    df["f_ground"] = (floor <= 0).fillna(False) | t.str.contains(GROUND_RE, regex=True)
    df["f_high"] = (floor >= HIGH_FLOOR).fillna(False) | t.str.contains(ATTIC_RE, regex=True) | attic_cat
    df["f_utilities"] = (df["price_net"].notna() & (df["price"] > df["price_net"])).astype(bool)
    for c in NEW_FLAGS:
        df[c] = df[c].astype(bool)
    return df


def _lakefront_street(df: pd.DataFrame) -> pd.Series:
    return _text(df, "street").str.contains(LAKEFRONT_STREET_RE, regex=True)


def plain_words(df: pd.DataFrame) -> pd.DataFrame:
    """The same flats without the advertiser's luxury / lakefront / pool words (an
    address on the lakefront still counts)."""
    return df.assign(f_luxury=False, f_pool=False, f_lakefront=_lakefront_street(df))


def flat_key(df: pd.DataFrame, with_price: bool = True) -> pd.Series:
    """Identity of a flat: point (4 decimals, ~10 m), rooms, m2 and, if `with_price`,
    the price rounded to 10. Rows with the same key are one flat listed more than once."""
    parts = [df["latitude"].round(4), df["longitude"].round(4), df["rooms"], df["living_space_m2"]]
    if with_price:
        parts.append(df["price"].round(-1))
    return pd.Series(["|".join(t) for t in zip(*(p.map(str) for p in parts))], index=df.index, dtype=object)


def dup_groups(df: pd.DataFrame) -> np.ndarray:
    """Group id per row (see flat_key): duplicates are kept in the same CV fold and
    are never each other's comparable."""
    key = flat_key(df)
    no_coords = (df["latitude"].isna() | df["longitude"].isna()).to_numpy()
    codes = pd.factorize(key)[0].astype(np.int64)
    codes[no_coords] = -1 - np.arange(int(no_coords.sum()))  # no coords: never grouped
    return codes


def flat_groups(df: pd.DataFrame) -> np.ndarray:
    """Group id per row, one per flat: `flat_id` where known, else dup_groups."""
    codes = dup_groups(df)
    if "flat_id" not in df.columns:
        return codes
    known = df["flat_id"].notna().to_numpy()
    ids = pd.factorize(df["flat_id"])[0] + codes.max() + 1
    return np.where(known, ids, codes)


def cv_folds(groups: np.ndarray, k: int = CV_FOLDS, seed: int = CV_SEED) -> np.ndarray:
    """Fold index per row (group-aware, fixed seed)."""
    uniq = np.unique(groups)
    perm = np.random.default_rng(seed).permutation(len(uniq))
    fold_of = dict(zip(uniq[perm], np.arange(len(uniq)) % k))
    return np.array([fold_of[g] for g in groups], dtype=np.int64)


def flat_folds(df: pd.DataFrame, groups: np.ndarray, k: int = CV_FOLDS, seed: int = CV_SEED) -> np.ndarray:
    """Fold per row from a hash of its `flat_id`, so that one new ad does not reshuffle
    all the others; rows without one are spread by `cv_folds`."""
    folds = cv_folds(groups, k, seed)
    if "flat_id" not in df.columns:
        return folds
    return np.array([f if pd.isna(i) else boost.stable_hash(seed, i) % k for i, f in zip(df["flat_id"], folds)],
                    dtype=np.int64)


def _area_levels(area: pd.Series) -> pd.Series:
    """Area names with the ones on fewer than MIN_AREA_LISTINGS rows pooled into "other"."""
    area = area.fillna("other").astype(str)
    counts = area.value_counts()
    return area.where(~area.isin(counts[counts < MIN_AREA_LISTINGS].index), "other")


def model_places(df: pd.DataFrame) -> pd.DataFrame:
    """Add the location the model works with: `_area_fe` and the PLACE_COLS.

    An ad without an address sits on its town's default pin (`loc_approx`). In Lugano that
    pin is in the centre, so the point would price a flat in Barbengo as a central one.
    Such a row takes the place its ad names (another municipality, a quarter, the
    outskirts) or, failing that, the level NO_ADDRESS, and the median coordinates and
    distances of the exactly located flats there (of all of them for a place without any).
    `place_unknown` marks the rows at NO_ADDRESS: nobody can tell what they should cost to
    the nearest quarter. `place_remote` marks those in Val Colla, by name or by an exact point:
    they are priced like the nearer outskirts, which is too high. Neither is ever "great"
    (flatprice.analysis.score)."""
    out = df.assign(_area_fe=df["area"], place_unknown=False, **{f"_{c}": df[c] for c in PLACE_COLS})
    approx = _flag(df, "loc_approx")
    lugano = df["area"].isin(LUGANO_PLACES).to_numpy()
    vague = approx & lugano
    out["place_remote"] = lugano & ~approx & (df["dist_center_km"] > REMOTE_KM).to_numpy()
    if vague.any():
        text = pd.Series("", index=df.index)
        for c in ("title", "street", "locality"):
            text += " | " + _text(df, c)
        place = pd.Series(NO_ADDRESS, index=df.index, dtype=object)
        for name, pattern in LUGANO_PLACES.items():
            place = place.where(~text.str.contains(pattern, regex=True), name)
        if "place_conflict" in df.columns:
            place = df["place_conflict"].where(df["place_conflict"].notna(), place)
        out.loc[vague, "_area_fe"] = place[vague]
        out["place_unknown"] = vague & (place == NO_ADDRESS).to_numpy()
        out["place_remote"] |= vague & (place == "Lugano outskirts").to_numpy() & text.str.contains(VALCOLLA, regex=True).to_numpy()
        exact = df[~approx]
        for c in PLACE_COLS:
            typical = exact.groupby("area")[c].median()
            out.loc[vague, f"_{c}"] = place[vague].map(typical).fillna(exact[c].median()).astype(float)
    out["_area_fe"] = _area_levels(out["_area_fe"])
    return out


@dataclass
class _Ctx:
    """What fills a missing value (medians of the listings), and the area levels."""

    areas: list[str]
    dist_fill: float
    lake_fill: float
    lat_fill: float
    lon_fill: float
    rooms_per_m2: float


def _context(df: pd.DataFrame) -> _Ctx:
    med = lambda c: float(df[f"_{c}"].median()) if df[f"_{c}"].notna().any() else 0.0  # noqa: E731
    rpm = (df["rooms"] / df["living_space_m2"]).median()
    return _Ctx(sorted(df["_area_fe"].unique()), med("dist_center_km"), med("dist_lake_km"), med("latitude"), med("longitude"),
                float(rpm) if pd.notna(rpm) else 1 / 30)


def _rooms(m: pd.DataFrame, ctx: _Ctx) -> np.ndarray:
    return m["rooms"].fillna(m["living_space_m2"] * ctx.rooms_per_m2).to_numpy(float)


def _dummies(m: pd.DataFrame, ctx: _Ctx) -> dict[str, np.ndarray]:
    """The 0/1 columns both models share, except the year buckets."""
    out = {n: m[c].to_numpy(float) for c, n in BASE_FLAGS}
    out |= {c[2:]: m[c].to_numpy(float) for c in NEW_FLAGS}
    return out | {f"area_{a}": (m["_area_fe"] == a).to_numpy(float) for a in ctx.areas}


def _design(m: pd.DataFrame, ctx: _Ctx, with_m2: bool, spec: ModelSpec) -> tuple[np.ndarray, list[str], np.ndarray]:
    """Design matrix, column names and per-column ridge penalty of the linear model
    (mirrored by estimate.regressors)."""
    lake = np.log1p(m["_dist_lake_km"].fillna(ctx.lake_fill).clip(*LAKE_CLIP).to_numpy(float))
    free = {"intercept": np.ones(len(m))}  # practically unpenalised
    shrunk: dict[str, np.ndarray] = {}  # DUMMY_LAMBDA
    if with_m2:
        m2, rooms = m["living_space_m2"].to_numpy(float), _rooms(m, ctx)
        size = np.log(m2 / SIZE_REF)
        free |= {"log_m2": size, "log_rooms": np.log(rooms)}
        shrunk |= {n: np.maximum(np.log(m2 / k) * (-1 if n == "size_lt50" else 1), 0) for n, k in SIZE_KNOTS.items()}
        shrunk["studio"] = (rooms < STUDIO_ROOMS).astype(float)
    else:
        free["rooms"] = m["rooms"].to_numpy(float)
    free["dist_center_km"] = m["_dist_center_km"].fillna(ctx.dist_fill).clip(*DIST_CLIP).to_numpy(float)
    free["log1p_dist_lake_km"] = lake
    shrunk |= _dummies(m, ctx)
    if not spec.words:
        shrunk = {n: v for n, v in shrunk.items() if f"f_{n}" not in WORD_FLAGS}
    bucket = m["year_built"].map(year_bucket)
    shrunk |= {f"year_{b}": (bucket == b).to_numpy(float) for b in YEAR_BUCKETS}
    if with_m2 and spec.interactions:
        shrunk |= {"log_m2:log1p_dist_lake_km": size * lake, "log_m2:lake_view": size * shrunk["lake_view"]}
    names = [*free, *shrunk]
    penalty = np.array([0.0] + [RIDGE_LAMBDA] * (len(free) - 1) + [DUMMY_LAMBDA] * len(shrunk))
    return np.column_stack([*free.values(), *shrunk.values()]), names, penalty


def _boost_inputs(m: pd.DataFrame, ctx: _Ctx, spec: ModelSpec) -> tuple[np.ndarray, list[str]]:
    """Inputs of the boosted trees (mirrored by estimate.boost_inputs); floor and year may be NaN."""
    m2, rooms = m["living_space_m2"].to_numpy(float), _rooms(m, ctx)
    cols = {"m2": m2, "rooms": rooms, "m2_per_room": m2 / rooms,
            "latitude": m["_latitude"].fillna(ctx.lat_fill).to_numpy(float),
            "longitude": m["_longitude"].fillna(ctx.lon_fill).to_numpy(float),
            "dist_center_km": m["_dist_center_km"].fillna(ctx.dist_fill).to_numpy(float),
            "dist_lake_km": m["_dist_lake_km"].fillna(ctx.lake_fill).to_numpy(float),
            "floor": m["floor"].to_numpy(float), "year_built": m["year_built"].to_numpy(float),
            **_dummies(m, ctx)}
    if not spec.words:
        cols = {n: v for n, v in cols.items() if f"f_{n}" not in WORD_FLAGS}
    return np.column_stack(list(cols.values())), list(cols)


def _ridge(X: np.ndarray, y: np.ndarray, pen: np.ndarray, robust: bool = False, max_iter: int = 50) -> np.ndarray:
    """Ridge regression; with robust=True, Huber IRLS (scale = 1.4826 * MAD of residuals)."""
    w = np.ones(len(y))
    beta = np.zeros(X.shape[1])
    for _ in range(max_iter if robust else 1):
        Xw = X * w[:, None]
        beta, *_ = np.linalg.lstsq(X.T @ Xw + np.diag(pen), Xw.T @ y, rcond=None)
        if not robust:
            break
        r = y - X @ beta
        s = 1.4826 * np.median(np.abs(r - np.median(r)))
        if not s > 1e-9:
            s = float(np.std(r)) or 1.0
        w_new = np.minimum(1.0, HUBER_C * s / np.maximum(np.abs(r), 1e-12))
        done = np.max(np.abs(w_new - w)) < 1e-6
        w = w_new
        if done:
            break
    return beta


def class_estimates(df: pd.DataFrame, ctx: _Ctx, train: np.ndarray, predict: np.ndarray, with_m2: bool,
                    spec: ModelSpec, folds: np.ndarray) -> dict:
    """Log estimates of one model class for the rows in `predict`: out-of-fold for
    training rows (fit without that row's fold, averaged over the splits in `folds`), full
    fit for the others.

    "linear", "final" (linear and trees averaged) and "plain" (final without the
    advertiser's words) per row, plus the full fit's "coefs" and "boost" model."""
    y = np.log(df["price"].to_numpy(float))
    variants = [df, plain_words(df)] if spec.words else [df]
    X = [_design(d, ctx, with_m2, spec)[0] for d in variants]
    _, names, pen = _design(df, ctx, with_m2, spec)
    w = spec.boost_weight if with_m2 else 0.0
    Z = [_boost_inputs(d, ctx, spec)[0] for d in variants] if w else []
    flat = df["flat_id"] if "flat_id" in df.columns else [None] * len(df)
    ids = np.array([k if pd.isna(i) else i for k, i in enumerate(flat)], dtype=object)

    def fit(rows):
        beta = _ridge(X[0][rows], y[rows], pen, spec.robust_no_m2 and not with_m2)
        return beta, boost.fit(Z[0][rows], y[rows], ids[rows], _boost_inputs(df, ctx, spec)[1]) if w else None

    out = {k: np.where(predict, 0.0, np.nan) for k in ("linear", "final", "plain")}

    def add(rows, model, share):
        beta, trees = model
        out["linear"][rows] += share * (X[0][rows] @ beta)
        for key, i in (("final", 0), ("plain", len(variants) - 1)):
            lin = X[i][rows] @ beta
            out[key][rows] += share * ((1 - w) * lin + w * boost.predict(trees, Z[i][rows]) if w else lin)

    full = fit(train)
    if (predict & ~train).any():
        add(predict & ~train, full, 1.0)
    for split in folds:
        for f in np.unique(split[train]):
            rest = train & (split != f)
            test = predict & train & (split == f)
            if test.any():
                add(test, fit(rest) if rest.sum() > X[0].shape[1] // 4 else full, 1 / len(folds))
    coefs = dict(zip(names, full[0].tolist()))
    slope = size_slope(X[0][train], coefs, df["living_space_m2"].to_numpy(float)[train]) if with_m2 else coefs["rooms"]
    return {**out, "coefs": coefs, "size_slope": float(slope),
            "boost": boost.pack(full[1], _boost_inputs(df, ctx, spec)[1]) if w else None}


def size_slope(X: np.ndarray, coefs: dict[str, float], m2: np.ndarray) -> float:
    """Average change of the fitted log price per unit of log m2: the least-squares
    slope of all size terms over the training rows (the size curve is not a line)."""
    terms = [i for i, n in enumerate(coefs) if n.startswith(("log_m2", "size_"))]
    curve = X[:, terms] @ np.array(list(coefs.values()))[terms]
    size = np.log(m2)
    return float(np.cov(curve, size, bias=True)[0, 1] / np.var(size)) if np.var(size) > 0 else 0.0


def comparables(df: pd.DataFrame, pool: np.ndarray, target: np.ndarray, with_m2: bool, slope: float,
                groups: np.ndarray) -> dict[int, dict]:
    """Row -> its comparables among `pool` (see module doc), nearest first: "rows",
    "logs" (log prices moved to this flat's size). Rows with fewer than COMPS_MIN
    comparables keep what was found but get no "logs".

    A neighbour whose point is only approximate (`loc_approx`) is no neighbour of a flat
    with an exact address, unless there are too few others."""
    lat, lon = df["latitude"].to_numpy(float), df["longitude"].to_numpy(float)
    feats = [lon * KX / COMPS_SCALE["km"], lat * KY / COMPS_SCALE["km"]]
    if with_m2:
        m2 = df["living_space_m2"]
        size = np.log(m2.to_numpy(float))
        feats += [size / COMPS_SCALE["log_m2"], df["rooms"].fillna(m2 / 30).to_numpy(float) / COMPS_SCALE["rooms"]]
    else:
        size = df["rooms"].to_numpy(float)
        feats += [size / COMPS_SCALE["rooms"]]
    Z = np.column_stack(feats)
    ok = np.isfinite(Z).all(axis=1)
    approx = _flag(df, "loc_approx")
    y = np.log(df["price"].to_numpy(float))
    pidx = np.flatnonzero(pool & ok)
    out = {}
    for i in np.flatnonzero(target & ok) if len(pidx) else ():
        d = np.sqrt(((Z[pidx] - Z[i]) ** 2).sum(axis=1))
        d[groups[pidx] == groups[i]] = np.inf  # itself and its other ads
        d[d > COMPS_MAX_DIST] = np.inf
        exact = np.where(approx[pidx], np.inf, d)
        if not approx[i] and np.isfinite(exact).sum() >= COMPS_MIN:
            d = exact
        order = np.argsort(d, kind="stable")[:COMPS_K]
        j = pidx[order[np.isfinite(d[order])]]
        out[i] = {"rows": j, "logs": y[j] + slope * (size[i] - size[j]) if len(j) >= COMPS_MIN else None}
    return out


def building_evidence(df: pd.DataFrame, dev: np.ndarray, pool: np.ndarray, groups: np.ndarray
                      ) -> tuple[np.ndarray, np.ndarray]:
    """(number of other flats of `pool` within BUILDING_KM, mean of their `dev`) per row.

    Exact points only: ads on a town-centre pin are not neighbours. While `loc_approx`
    is unknown nothing is claimed. Several ads of one flat count once."""
    count, mean = np.zeros(len(df), dtype=np.int64), np.full(len(df), np.nan)
    if "loc_approx" not in df.columns:
        return count, mean
    x, y = df["longitude"].to_numpy(float) * KX, df["latitude"].to_numpy(float) * KY
    exact = np.isfinite(x) & np.isfinite(y) & ~_flag(df, "loc_approx")
    pidx = np.flatnonzero(pool & exact & np.isfinite(dev))
    dev = np.clip(dev, -BUILDING_CLIP, BUILDING_CLIP)
    for i in np.flatnonzero(exact):
        near = pidx[np.hypot(x[pidx] - x[i], y[pidx] - y[i]) <= BUILDING_KM]
        near = near[groups[near] != groups[i]]
        if len(near):
            per_flat = pd.Series(dev[near]).groupby(groups[near]).mean()
            count[i], mean[i] = len(per_flat), per_flat.mean()
    return count, mean


def _metrics(y: np.ndarray, pred: np.ndarray) -> dict:
    ok = np.isfinite(y) & np.isfinite(pred)
    if not ok.any():
        return {"n": 0, "rmse_log": None, "mae_pct": None, "r2": None}
    r = y[ok] - pred[ok]
    ss_tot = float(np.sum((y[ok] - y[ok].mean()) ** 2))
    return {
        "n": int(ok.sum()),
        "rmse_log": float(np.sqrt(np.mean(r ** 2))),
        "mae_pct": float(np.mean(np.abs(np.exp(-r) - 1)) * 100),  # |fair/rent - 1|
        "r2": float(1 - np.sum(r ** 2) / ss_tot) if ss_tot > 0 else None,
    }


def _median_fallback(df: pd.DataFrame, mask: pd.Series) -> pd.Series:
    """Fair rent from medians for rows in mask: area median CHF/m2 * m2, else
    global median CHF/m2 * m2, else median CHF/room * rooms."""
    out = pd.Series(np.nan, index=df.index)
    area = df["area"].fillna("other").astype(str)
    rate_area = df.groupby(area)["chf_per_m2"].median()
    rate_global = df["chf_per_m2"].median()
    rate = area.map(rate_area).fillna(rate_global)
    by_m2 = rate * df["living_space_m2"]
    per_room = (df["price"] / df["rooms"]).median()
    by_room = per_room * df["rooms"]
    out[mask] = by_m2[mask].fillna(by_room[mask])
    return out


def prepare(df: pd.DataFrame, seed: int = CV_SEED, splits: int = CV_SPLITS
            ) -> tuple[pd.DataFrame, _Ctx, np.ndarray, np.ndarray]:
    """Columns, features, area levels, flat groups and CV folds (splits, rows), one split
    for each of the seeds from `seed` on."""
    df = model_places(add_features(_ensure_cols(df)).reset_index(drop=True))
    groups = flat_groups(df)
    return df, _context(df), groups, np.stack([flat_folds(df, groups, seed=seed + s) for s in range(splits)])


def _flag(df: pd.DataFrame, col: str) -> np.ndarray:
    """Boolean column as an array (all False when absent)."""
    return df[col].fillna(False).astype(bool).to_numpy() if col in df.columns else np.zeros(len(df), bool)


@dataclass(frozen=True)
class Masks:
    """Row roles of a prepared frame (see fit_fair_price)."""

    has_m2: np.ndarray  # priced (or predict-only) rows with living space
    has_rooms: np.ndarray  # priced (or predict-only) rows with rooms
    train: np.ndarray  # rows the model may learn from: regular kinds only
    scored: np.ndarray  # rows whose CV error is reported: regular, trusted, published


def masks(df: pd.DataFrame) -> Masks:
    """`_predict_only` rows get an estimate but never train; `data_suspect` rows
    neither train nor count; `_train_only` rows train but do not count."""
    predict_only = _flag(df, "_predict_only")
    price_ok = df["price"].notna().to_numpy() | predict_only
    train = (df["listing_kind"] == "regular").to_numpy() & ~_flag(df, "data_suspect") & ~predict_only
    return Masks(has_m2=df["living_space_m2"].notna().to_numpy() & price_ok,
                 has_rooms=df["rooms"].notna().to_numpy() & price_ok,
                 train=train, scored=train & ~_flag(df, "_train_only"))


def offer_type_of(df: pd.DataFrame) -> str:
    """Offer type of the priced rows (rows without one count as rentals)."""
    if "offer_type" not in df.columns:
        return "rent"
    own = df.loc[~_flag(df, "_predict_only"), "offer_type"].dropna()
    return str(own.iloc[0]) if len(own) else "rent"


def too_good(df: pd.DataFrame, fair: np.ndarray, scam_max_price: float, sale: bool) -> np.ndarray:
    """Rows priced so far below `fair` that a scam or a data error is likelier than a deal."""
    price = df["price"].to_numpy(float)
    no_coords = (df["latitude"].isna() | df["longitude"].isna()).to_numpy()
    with np.errstate(invalid="ignore"):
        deal = (price / fair - 1) * 100
        return (((deal < SCAM_DEAL_PCT) & (price <= scam_max_price))
                | (no_coords & (deal < NO_COORDS_SCAM_DEAL_PCT))
                | (sale & (deal < SALE_SCAM_DEAL_PCT)))


def error_split(mse, mse_m2: float):
    """(sigma, tau2) for a squared error `mse` (number or array) of price against fair price,
    given the CV MSE of the flats with m2 (see module doc)."""
    tau2 = DEAL_SHARE * np.minimum(mse, mse_m2)
    return np.sqrt(np.maximum(mse - tau2, SIGMA_FLOOR ** 2)), tau2


def fit_margin(fair_log: np.ndarray, unstated: np.ndarray, u: np.ndarray) -> dict[str, float]:
    """How a listing's error depends on its fair price and on whether utilities are stated.

    `u`: squared error over the CV MSE of the class. Gamma regression with a log link,
    log E[u] = base + fair * (fair_log - ref) + unstated * (1 if utilities are not stated),
    slopes slightly shrunk. See `margin`."""
    ref = float(np.median(fair_log))
    X = np.column_stack([fair_log - ref, unstated.astype(float)])
    mean, sd = X.mean(axis=0), X.std(axis=0)
    Z = (X - mean) / np.where(sd > 0, sd, 1.0)
    D = np.column_stack([np.ones(len(Z)), Z])
    pen = np.diag([0.0, MARGIN_LAMBDA, MARGIN_LAMBDA])
    beta = np.array([math.log(u.mean()), 0.0, 0.0])
    for _ in range(100):  # Fisher scoring: constant weights, so a least-squares step each time
        eta = np.clip(D @ beta, -6.0, 6.0)
        new = np.linalg.solve(D.T @ D + pen, D.T @ (eta + u * np.exp(-eta) - 1))
        done = np.max(np.abs(new - beta)) < 1e-9
        beta = new
        if done:
            break
    slope = beta[1:] / np.where(sd > 0, sd, 1.0)
    return {"ref": ref, "base": float(beta[0] - slope @ mean), "fair": float(slope[0]), "unstated": float(slope[1])}


def margin(m: dict[str, float], fair_log, unstated):
    """Factor on the class's error for these listings (mirrored in web/estimate.js)."""
    return np.clip(np.exp((m["base"] + m["fair"] * (fair_log - m["ref"]) + m["unstated"] * unstated) / 2), *MARGIN_CLIP)


def fit_fair_price(df: pd.DataFrame, min_listings: int = 30, spec: ModelSpec | None = None,
                  scam_max_price: float = RENT.scam_max_price) -> tuple[pd.DataFrame, dict]:
    """Add fair_price, deal_pct, model_confidence ("high"/"low"/None), suspicious,
    listing_kind, place_unknown, place_remote, fair_sigma_log, price_sigma_log, fair_method and the evidence columns
    hedonic_price, fair_price_no_size, fair_price_plain_words, n_comps, comps, comps_price,
    comps_spread, comps_detail, building_n, building_dev_log (see module doc).

    `spec`: default spec_for the frame's offer type.
    `scam_max_price`: a deal below SCAM_DEAL_PCT is "too good to be true" only
    up to this price (OfferProfile.scam_max_price); sales below SALE_SCAM_DEAL_PCT always are.
    Rows with a true ``_predict_only`` column get an estimate only (see module doc).

    Rows with ``data_suspect`` are kept out of training and comparables and are
    marked ``suspicious`` (not scored), but still get an estimate.

    Returns (df, model_info) with the rows in their order. model_info: method, r2, n,
    rmse_log, coefs of the with-m2 model (r2 / rmse_log out-of-fold), the no-m2 model's
    under "fallback", sigma and tau2 per class, and "boost", the trees for estimate.model_card.
    """
    sale = offer_type_of(df) == "buy"
    spec = spec or spec_for("buy" if sale else "rent")
    df, ctx, groups, folds = prepare(df)
    n, y, mk = len(df), np.log(df["price"].to_numpy(float)), masks(df)
    has_m2, has_rooms = mk.has_m2, mk.has_rooms

    logp, linear, plain, no_size, sigma, price_sigma = (np.full(n, np.nan) for _ in range(6))
    method, conf = np.full(n, None, dtype=object), np.full(n, None, dtype=object)
    near: dict[int, dict] = {}
    info: dict = {"method": "ridge+trees" if spec.boost_weight else "ridge", "r2": None, "n": 0, "rmse_log": None,
                  "coefs": {}, "fallback": {"r2": None, "n": 0, "rmse_log": None, "coefs": {}},
                  "cv_folds": CV_FOLDS, "cv_splits": CV_SPLITS, "spec": asdict(spec), "sigma": {}, "tau2": {},
                  "margin": None}

    def run(cls: str, predict, target, scored) -> tuple[dict, np.ndarray]:
        """Fit one class, estimate `predict`, publish that for `target` with its comparables
        and errors. Returns (summary for model_info, log estimates)."""
        train = predict & mk.train
        res = class_estimates(df, ctx, train, predict, cls == "high", spec, folds)
        fin = res["final"]
        t = target & np.isfinite(fin)
        logp[t], linear[t], plain[t], conf[t] = fin[t], res["linear"][t], res["plain"][t], cls
        method[t] = "hedonic+trees" if res["boost"] else "hedonic"
        pool = train & ~too_good(df, np.exp(fin), scam_max_price, sale)
        near.update(comparables(df, pool, t, cls == "high", res["size_slope"], groups))
        cv = _metrics(y[scored], fin[scored])
        cv["rmse_log"] = cv["rmse_log"] or DEFAULT_SIGMA
        sig, tau2 = map(float, error_split(cv["rmse_log"] ** 2, info.get("high", cv)["rmse_log"] ** 2))
        sigma[t], price_sigma[t] = sig, math.sqrt(sig ** 2 + tau2)
        info["sigma"][cls], info["tau2"][cls] = sig, tau2
        if res["boost"]:
            info["boost"] = res["boost"]
        return {**cv, "n_cv": cv["n"], "n": int(train.sum()), "sigma": sig, "tau2": tau2, "coefs": res["coefs"],
                "size_slope": res["size_slope"]}, fin

    if (has_m2 & mk.train).sum() >= min_listings:
        info["high"], _ = run("high", has_m2, has_m2, has_m2 & mk.scored)
        info.update({k: info["high"][k] for k in ("r2", "n", "rmse_log", "coefs")})
        if (has_rooms & mk.train).sum() >= min_listings:
            # sigma from the rows the fallback actually serves (no m2) when there are enough
            served = has_rooms & mk.scored & ~has_m2
            info["fallback"], low = run("low", has_rooms, ~has_m2 & has_rooms,
                                        served if served.sum() >= 30 else has_rooms & mk.scored)
            no_size = np.where(has_m2, low, np.nan)
    else:
        info["method"] = "median"
        info["n"] = int(has_m2.sum())
    rest = ~np.isfinite(logp) & (has_m2 | has_rooms)
    if rest.any():
        v = _median_fallback(df, pd.Series(rest, index=df.index)).to_numpy(float)
        ok = rest & np.isfinite(v) & (v > 0)
        logp[ok] = plain[ok] = np.log(v[ok])
        sigma[ok] = price_sigma[ok] = DEFAULT_SIGMA
        method[ok], conf[ok] = "median", "low"

    if spec.row_margin and info["method"] != "median":
        known = mk.scored & np.isfinite(logp) & (method != "median") & ~too_good(df, np.exp(logp), scam_max_price, sale)
        unstated = ~df["f_utilities"].to_numpy(bool)
        if known.sum() >= min_listings:
            m = fit_margin(logp[known], unstated[known], ((y - logp)[known] / price_sigma[known]) ** 2)
            rows = np.isfinite(logp) & (method != "median")
            mse_m2 = info["high"]["rmse_log"] ** 2
            mse = (price_sigma * margin(m, logp, unstated)) ** 2
            sigma[rows], tau2 = error_split(mse[rows], mse_m2)
            price_sigma[rows] = np.sqrt(sigma[rows] ** 2 + tau2)
            info["margin"] = {**m, "clip": list(MARGIN_CLIP), "share": DEAL_SHARE, "mse_m2": mse_m2, "floor": SIGMA_FLOOR}

    df["fair_price"] = np.round(np.exp(logp), 0)
    df["hedonic_price"] = np.round(np.exp(linear), 0)
    df["fair_price_no_size"] = np.round(np.exp(no_size), 0)
    df["fair_price_plain_words"] = np.round(np.exp(plain), 0)
    df["fair_sigma_log"] = sigma
    df["price_sigma_log"] = price_sigma
    df["fair_method"] = method
    df["model_confidence"] = conf
    df["deal_pct"] = (df["price"] / df["fair_price"] - 1) * 100
    df["suspicious"] = too_good(df, df["fair_price"].to_numpy(float), scam_max_price, sale) | _flag(df, "data_suspect")
    for col, values in _comps_columns(df, near).items():
        df[col] = values
    pool = mk.train & ~df["suspicious"].to_numpy()
    df["building_n"], df["building_dev_log"] = building_evidence(df, y - logp, pool, groups)

    info["kinds"] = df["listing_kind"].value_counts().to_dict()
    # What it takes to price a flat that is not in the data (flatprice.analysis.estimate).
    known = df.loc[has_m2 & mk.train, "f_utilities"]
    info["ctx"] = {**asdict(ctx), "f_utilities_mean": float(known.mean()) if len(known) else 0.0}
    return df.drop(columns=["_area_fe", *(f"_{c}" for c in PLACE_COLS)]), info


def _comps_columns(df: pd.DataFrame, near: dict[int, dict]) -> dict[str, list]:
    """The published columns describing each row's comparables."""
    keys = df["key"].astype(str).tolist() if "key" in df.columns else [str(i) for i in range(len(df))]
    val = {c: df[c].to_numpy(float) for c in ("price", "living_space_m2", "rooms")}
    listed = ~_flag(df, "_train_only")
    known = lambda v: None if math.isnan(v) else float(v)  # noqa: E731
    out: dict[str, list] = {c: [] for c in ("n_comps", "comps", "comps_price", "comps_spread", "comps_detail")}
    for i in range(len(df)):
        c = near.get(i, {"rows": [], "logs": None})
        logs = c["logs"]
        used = c["rows"] if logs is not None else []
        out["n_comps"].append(len(c["rows"]))
        out["comps"].append([keys[j] for j in used[:5]])
        out["comps_price"].append(round(math.exp(np.median(logs))) if len(used) else np.nan)
        out["comps_spread"].append(float(np.std(logs, ddof=1)) if len(used) else np.nan)
        out["comps_detail"].append([
            {"key": keys[j], "price": float(val["price"][j]), "adjusted": round(math.exp(a)),
             "m2": known(val["living_space_m2"][j]), "rooms": known(val["rooms"][j]), "active": bool(listed[j])}
            for j, a in zip(used, logs if len(used) else [])])
    return out
