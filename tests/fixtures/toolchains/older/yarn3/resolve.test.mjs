import assert from "node:assert/strict";
import test from "node:test";
import resolve from "resolve";

test("a package that Yarn patches itself is there, installed by Yarn 3", () => {
  assert.match(resolve.sync("resolve", { basedir: import.meta.dirname }), /node_modules\/resolve\/index\.js$/);
});
