import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {periodRows} from "../web/history.mjs";
const {history:h} = JSON.parse(readFileSync("web/binance-statistics.json"));
const all = [h.preAnnouncement, ...h.operations];
assert.deepEqual(periodRows(all, "all"), all);
assert.equal(periodRows(h.operations, "window").length, 11);
assert.deepEqual(periodRows(h.operations, "seven"), all.slice(-7));
const complete = date => ({date, missing:0, draws:1});
const one = complete("2026-12-31"), two = complete("2027-01-01"), four = complete("2027-01-03");
for (const range of ["seven", "window", "all"]) {
  assert.deepEqual(periodRows([], range), []);
  assert.deepEqual(periodRows([one], range), [one]);
  assert.deepEqual(periodRows([two,one], range), [one,two]);
}
assert.deepEqual(periodRows([one,two,four],"all")[2], {date:"2027-01-02"});
assert.deepEqual(periodRows([one,two,four],"window"), [four]);
assert.deepEqual(periodRows([one,{...two,missing:1},four],"seven"), [one,four]);
assert.deepEqual(periodRows([...all,complete("2026-12-14")],"seven").at(-1).date,"2026-12-14");
console.log("UTC ranges OK");
const zero = {...two, draws:0, gasWei:"0", transactions:0, debitUSDT:0};
assert.deepEqual(periodRows([one,zero],"window"), [one,zero]);
assert.deepEqual(periodRows([one,zero,four],"all").map(d=>d.draws), [1,0,undefined,1]);
