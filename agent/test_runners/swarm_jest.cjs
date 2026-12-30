// Reporter of jest: what became of every test, in report.json beside this file, which is
// in a new directory outside the repository.
const fs = require("node:fs");
const path = require("node:path");

const WORDS = { passed: "passed", failed: "failed" }; // pending, todo, disabled, skipped: not run

// `test.failing` passes when it fails. jest 30 says which tests are such; for one before
// it, the call is looked for in the test's file, by its title. What stands for a value
// there — %s and $name of `test.failing.each`, ${name} — is any text.
const CALL = /\.\s*failing(\s*\.\s*each\b[^]*?[)`])?\s*\(\s*(["'`])((?:\\[^]|(?!\2)[^])*)\2/g;
const literal = (text) => text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
const failing = (test, file) => {
  if (test.failing !== undefined) return test.failing;
  const source = fs.existsSync(file) ? fs.readFileSync(file, "utf8") : "";
  return [...source.matchAll(CALL)].some(([, each, quote, title]) => {
    const value = [each && "%[psdifjoc#$]|\\$[\\w.#]+", quote === "`" && "\\$\\{[^}]*\\}"].filter(Boolean).join("|");
    const texts = value ? title.split(new RegExp(value)) : [title];
    const said = texts.map((text) => literal(text.replace(/\\([^])/g, "$1")));
    return new RegExp(`^${said.join("[^]*")}$`).test(test.title);
  });
};

module.exports = class {
  onRunComplete(_contexts, results) {
    const tests = [];
    const errors = [];
    for (const file of results.testResults) {
      if (file.testExecError) {
        errors.push({ file: file.testFilePath, said: String(file.failureMessage ?? "").slice(0, 3000) });
      }
      for (const test of file.testResults) {
        tests.push({
          file: file.testFilePath,
          path: [...test.ancestorTitles, test.title],
          outcome: failing(test, file.testFilePath) ? "xfailed" : (WORDS[test.status] ?? "skipped"),
          said: (test.failureMessages ?? []).join("\n").slice(0, 3000),
        });
      }
    }
    fs.writeFileSync(path.join(__dirname, "report.json"), JSON.stringify({ tests, errors }));
  }
};
