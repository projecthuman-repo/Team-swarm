// Reporter of vitest: what became of every test, in report.json beside this file, which
// is in a new directory outside the repository. vitest 3 and later call onTestRunEnd,
// those before it onFinished; 3 calls both, with the same tests.
import { writeFileSync } from "node:fs";

const REPORT = new URL("report.json", import.meta.url);
const WORDS = { pass: "passed", passed: "passed", fail: "failed", failed: "failed" };
const told = (errors) => (errors ?? []).map((e) => e?.stack ?? e?.message ?? String(e)).join("\n").slice(0, 3000);
const outcomeOf = (mode, fails, state) =>
  mode === "skip" || mode === "todo" || state === "skip" || state === "skipped"
    ? "skipped"
    : fails
      ? "xfailed" // `test.fails` passes when it fails
      : (WORDS[state] ?? "not run");

export default class {
  onTestRunEnd(modules) {
    const tests = [];
    const errors = [];
    for (const module of modules) {
      const file = module.moduleId;
      if (module.errors().length) errors.push({ file, said: told(module.errors()) });
      for (const test of module.children.allTests()) {
        const names = [test.name];
        for (let up = test.parent; up && up.type === "suite"; up = up.parent) names.unshift(up.name);
        const result = test.result();
        const outcome = outcomeOf(test.options.mode, test.options.fails, result?.state);
        tests.push({ file, path: names, outcome, said: told(result?.errors) });
      }
    }
    writeFileSync(REPORT, JSON.stringify({ tests, errors }));
  }

  onFinished(files = []) {
    const tests = [];
    const errors = [];
    const walk = (task, file, names) => {
      if (task.tasks) {
        for (const one of task.tasks) walk(one, file, [...names, one.name]);
        return;
      }
      const outcome = outcomeOf(task.mode, task.fails, task.result?.state);
      tests.push({ file, path: names, outcome, said: told(task.result?.errors) });
    };
    for (const file of files) {
      if (file.result?.errors?.length) errors.push({ file: file.filepath, said: told(file.result.errors) });
      walk(file, file.filepath, []);
    }
    writeFileSync(REPORT, JSON.stringify({ tests, errors }));
  }
}
