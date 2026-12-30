import { once } from "node:events";

import { createApp } from "../../src/app.js";

/** The application on a port of its own for one test, and a client for it. */
export async function api(t, options) {
  const server = createApp(options).listen(0, "127.0.0.1");
  await once(server, "listening");
  t.after(() => server.close());
  const base = `http://127.0.0.1:${server.address().port}`;

  return async (method, path, body, headers = { "content-type": "application/json" }) => {
    const res = await fetch(base + path, {
      method,
      ...(body !== undefined && {
        headers,
        body: typeof body === "string" ? body : JSON.stringify(body),
      }),
    });
    return { status: res.status, headers: res.headers, body: await res.json() };
  };
}

export function anOrder(changes = {}) {
  return {
    email: "ada@example.com",
    currency: "EUR",
    lines: [
      { sku: "MUG-0001", quantity: 2, unitPrice: 1250 },
      { sku: "TEA-0042", quantity: 1, unitPrice: 899 },
    ],
    shipTo: {
      name: "Ada Lovelace",
      street: "12 St James's Square",
      city: "London",
      postalCode: "SW1Y 4LB",
      country: "GB",
    },
    ...changes,
  };
}
