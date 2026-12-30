import { expect, test } from "bun:test";
import isNumber from "is-number";

test("a dependency of the lockfile is there", () => {
  expect(isNumber("4")).toBe(true);
});
