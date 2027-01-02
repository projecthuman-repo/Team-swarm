import isNumber from "is-number";
// named by no manifest, only here and in deno.lock
import { equal } from "jsr:@std/assert@1/equal";

Deno.test("a dependency of the lockfile is there", () => {
  if (!equal(isNumber("4"), true)) throw new Error("not a number");
});
