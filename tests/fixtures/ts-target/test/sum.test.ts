import { test } from "node:test";
import { strictEqual } from "node:assert";
import { sum } from "../src/sum.js";

test("sum adds every value", () => {
  strictEqual(sum([1, 2, 3]), 6);
});
