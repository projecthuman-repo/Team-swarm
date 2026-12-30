// Loaded before Yarn in the build of a target image (deploy/Containerfile.target; PHC-fit
// round, lane D, D1). Yarn runs an `exec:` package's script, and git, while it resolves:
// before it compares the lockfile, and whatever --mode or enableScripts say. No code of a
// repository or a package runs in Yarn's own process, so one that can start no other runs none.
"use strict";
const children = require("node:child_process");
const refuse = (what) => {
  throw new Error(`a target image's build starts no program for a lockfile: ${what}`);
};
for (const name of Object.keys(children))
  if (name !== "ChildProcess" && typeof children[name] === "function") children[name] = refuse;
children.ChildProcess.prototype.spawn = (options) => refuse(options && options.file);
