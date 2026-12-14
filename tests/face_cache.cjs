const assert = require("node:assert/strict");
const crypto = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");

// Local test fixture only. Resolve by the complete catalogue URL, including language.
module.exports = function faceCache(dir) {
  const index = JSON.parse(fs.readFileSync(path.join(dir, "index.json"), "utf8"));
  return route => {
    const entry = index[route.request().url()];
    assert(entry && ["ok", "cached"].includes(entry.status), "unindexed card face");
    const body = fs.readFileSync(path.join(dir, path.basename(entry.file)));
    assert.equal(crypto.createHash("sha256").update(body).digest("hex"), entry.sha256);
    assert.equal(body.toString("ascii", 8, 12), "WEBP");
    return route.fulfill({ body, contentType: "image/webp" });
  };
};
