/** An answer other than 2xx, as RFC 9457 has it: thrown anywhere, written by `problems`. */
export class Problem extends Error {
  constructor(status, title, more = {}) {
    super(title);
    this.status = status;
    this.more = more;
  }
}

export function notFound(req, _res) {
  throw new Problem(404, `Nothing at ${req.method} ${req.path}`);
}

/** The last handler. Express knows an error handler by its four parameters. */
export function problems(log) {
  return (err, _req, res, next) => {
    if (res.headersSent) return next(err);
    let { status, message: title, more } = err;
    if (!(err instanceof Problem)) {
      // the body parser's own errors carry a status and say whether they may be shown
      const shown = err.expose === true && status >= 400 && status < 500;
      if (!shown) log.error(err);
      status = shown ? status : 500;
      title = shown ? err.message : "Internal error";
      more = {};
    }
    res.status(status).type("application/problem+json").json({ status, title, ...more });
  };
}
