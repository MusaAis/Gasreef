import fs from "node:fs";
import path from "node:path";
import {fileURLToPath} from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const constantsFile = path.resolve(here, "../fixtures/shared/constants.json");
const fixture = JSON.parse(fs.readFileSync(constantsFile, "utf8")).cases[0].expect;

export const CHAIN_ID = fixture.chain_id;
export const ADDRESSES = Object.freeze(fixture.addresses);
export const SELECTORS = Object.freeze(fixture.selectors);
export const TOPICS = Object.freeze(fixture.topics);
export const CHECK_IDS = Object.freeze(fixture.check_ids);
export const DECISIONS = Object.freeze(fixture.decisions);
export const OUTCOMES = Object.freeze(fixture.outcomes);
export const SPONSORS = Object.freeze({
  warmup: ADDRESSES.warmup,
  core: ADDRESSES.core,
  challenge: ADDRESSES.challenge,
});
export const PUBLIC_RPC = "https://atlantic.dplabs-internal.com";
export const EXPLORER = "https://atlantic.pharosscan.xyz";
