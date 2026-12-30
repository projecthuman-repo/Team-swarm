import assert from "node:assert/strict";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { realpathSync } from "node:fs";
import ms from "ms";

test("the package is the locked one, from the image", () => {
  assert.equal(ms("2 days"), 172_800_000);
  const there = realpathSync(fileURLToPath(import.meta.resolve("ms")));
  assert.match(there, /^\/opt\/swarm-deps\/[0-9a-f]{64}\/node_modules\//);
});
