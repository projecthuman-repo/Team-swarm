// Reporter of Node's own test runner (`node --test`): what became of every test. Node
// writes what it yields to report.json, in a new directory outside the repository.
import path from "node:path";

const outcomeOf = (event) => {
  const d = event.data;
  if (d.skip !== undefined && d.skip !== false) return "skipped";
  if (d.todo !== undefined && d.todo !== false) return "skipped"; // a failing `todo` is no failure
  if (d.expectFailure !== undefined && d.expectFailure !== false) return "xfailed";
  return event.type === "test:pass" ? "passed" : "failed";
};
const why = (reason) => (typeof reason === "string" ? reason : "");
const told = (error) => {
  const cause = error?.cause ?? error;
  return String(cause?.stack ?? cause?.message ?? cause ?? "").slice(0, 3000);
};

export default async function* report(source) {
  const tests = [];
  const errors = [];
  const open = new Map(); // file -> the names around the test that runs, by depth
  for await (const event of source) {
    const d = event.data;
    if (event.type === "test:start") {
      const around = open.get(d.file) ?? [];
      around.length = d.nesting;
      around[d.nesting] = d.name;
      open.set(d.file, around);
    } else if (event.type === "test:pass" || event.type === "test:fail") {
      const names = [...(open.get(d.file) ?? []).slice(0, d.nesting), d.name];
      const outcome = outcomeOf(event);
      const said = outcome === "skipped" ? why(d.skip) || why(d.todo) : told(d.details?.error);
      const isFile = d.nesting === 0 && d.file && path.resolve(d.name) === path.resolve(d.file);
      const isSuite = d.details?.type === "suite";
      if (!isFile && !isSuite) {
        tests.push({ file: d.file ?? null, path: names, outcome, said });
      } else if (event.type === "test:fail") {
        errors.push({ file: d.file ?? null, said }); // it could not be loaded, or a hook failed
      }
    }
  }
  yield JSON.stringify({ tests, errors });
}
