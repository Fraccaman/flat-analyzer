// Italian dictionary (see web/i18n.js), one file per page plus the shared texts and
// the data labels. A text used by several pages goes in common.js; a key may appear
// in one file only (tests/js/i18n.test.mjs).

import common from "./common.js";
import listings from "./listings.js";
import explain from "./explain.js";
import estimate from "./estimate.js";
import flat from "./flat.js";
import overview from "./overview.js";
import data from "./data.js";

export const PARTS = { common, listings, explain, estimate, flat, overview, data };
export default Object.assign({}, ...Object.values(PARTS));
