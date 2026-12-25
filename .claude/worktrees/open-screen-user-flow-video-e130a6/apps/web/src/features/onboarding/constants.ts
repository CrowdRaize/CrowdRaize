import { INDUSTRIES, INDUSTRY_LABEL, STAGES, STAGE_LABEL } from "@/features/startups/constants";
import type { StepKey } from "./types";

export { INDUSTRIES, INDUSTRY_LABEL, STAGES, STAGE_LABEL };
export { US_STATES } from "@/features/startups/constants";

const CODES =
  "AD AE AF AG AI AL AM AO AQ AR AS AT AU AW AX AZ BA BB BD BE BF BG BH BI BJ BL BM BN BO BQ BR BS BT BV BW BY BZ CA CC CD CF CG CH CI CK CL CM CN CO CR CU CV CW CX CY CZ DE DJ DK DM DO DZ EC EE EG EH ER ES ET FI FJ FK FM FO FR GA GB GD GE GF GG GH GI GL GM GN GP GQ GR GS GT GU GW GY HK HM HN HR HT HU ID IE IL IM IN IO IQ IR IS IT JE JM JO JP KE KG KH KI KM KN KP KR KW KY KZ LA LB LC LI LK LR LS LT LU LV LY MA MC MD ME MF MG MH MK ML MM MN MO MP MQ MR MS MT MU MV MW MX MY MZ NA NC NE NF NG NI NL NO NP NR NU NZ OM PA PE PF PG PH PK PL PM PN PR PS PT PW PY QA RE RO RS RU RW SA SB SC SD SE SG SH SI SJ SK SL SM SN SO SR SS ST SV SX SY SZ TC TD TF TG TH TJ TK TL TM TN TO TR TT TV TW TZ UA UG UM US UY UZ VA VC VE VG VI VN VU WF WS YE YT ZA ZM ZW".split(" ");

/** Country options as [code, name], United States first. Names come from the browser; the code is what the API stores. */
export function countryOptions(): Array<[string, string]> {
  let name = (c: string) => c;
  try {
    const dn = new Intl.DisplayNames(["en"], { type: "region" });
    name = (c) => dn.of(c) ?? c;
  } catch {
    /* older browsers: show the code */
  }
  const rest = CODES.filter((c) => c !== "US").map((c): [string, string] => [c, name(c)]).sort((a, b) => a[1].localeCompare(b[1]));
  return [["US", name("US")], ...rest];
}

export const STEP_LABEL: Record<StepKey, string> = { basics: "Basics", background: "Background", startup_history: "Startup history", preferences: "Investment preferences", cv: "CV", identity: "Verify identity" };
export const INVESTOR_TYPES: Array<[string, string]> = [["angel", "Angel investor"], ["vc", "Venture capital"], ["corporate", "Corporate investor"], ["other", "Other"]];
export const RISK: Array<[string, string]> = [["low", "Low"], ["medium", "Medium"], ["high", "High"]];
export const OUTCOMES: Array<[string, string]> = [["active", "Still active"], ["acquired", "Acquired"], ["closed", "Closed"], ["exited", "Exited"], ["other", "Other"]];
export const ID_TYPES: Array<[string, string]> = [["drivers_licence", "Driver's licence"], ["state_id", "State ID"], ["passport", "Passport"]];
export const DOC_LABEL: Record<string, string> = { id_front: "ID, front", id_back: "ID, back (passport: signature page)", selfie: "Selfie holding your ID" };
