import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

import addFormats from "ajv-formats";
import Ajv2020 from "ajv/dist/2020.js";

import { Problem } from "./problems.js";

const FOLDER = join(import.meta.dirname, "..", "schemas");

function compiler(options) {
  // every error at once: the bodies are small and the schemas bound their lists and strings
  const ajv = new Ajv2020({ allErrors: true, ...options });
  addFormats(ajv);
  for (const file of readdirSync(FOLDER).filter((name) => name.endsWith(".json"))) {
    ajv.addSchema(JSON.parse(readFileSync(join(FOLDER, file), "utf8")));
  }
  return ajv;
}

// a body has types of its own, so "2" is not 2 there; a query has nothing but strings
const bodies = compiler();
const queries = compiler({ coerceTypes: true, useDefaults: true });

function check(ajv, name) {
  const valid = ajv.getSchema(name);
  if (!valid) throw new Error(`no schema ${name} in ${FOLDER}`);
  return (data, where) => {
    if (valid(data)) return data;
    const errors = valid.errors
      .filter((e) => e.keyword !== "if") // it only says that `then` or `else` did not hold
      .map(({ instancePath, message, params }) => ({
        path: instancePath + (params.missingProperty ? `/${params.missingProperty}` : ""),
        message: params.additionalProperty ? `unknown: ${params.additionalProperty}` : message,
      }));
    throw new Problem(422, `The ${where} is not valid`, { errors });
  };
}

/** Middleware: the body must hold to the schema of this name. */
export function body(name) {
  const checked = check(bodies, name);
  return (req, _res, next) => {
    // without a JSON body Express 5 leaves req.body undefined
    if (req.body === undefined) throw new Problem(415, "Send a JSON body");
    checked(req.body, "body");
    next();
  };
}

/** Middleware: the query, with its types and defaults, in res.locals.query. */
export function query(name) {
  const checked = check(queries, name);
  return (req, res, next) => {
    // req.query is a getter in Express 5: what is changed in it is gone at the next read
    res.locals.query = checked({ ...req.query }, "query");
    next();
  };
}
