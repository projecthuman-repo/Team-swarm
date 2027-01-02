import assert from "node:assert/strict";
import { describe, test } from "node:test";

import { anOrder, api } from "./support/api.js";

const line = (changes) => anOrder({
  lines: [{ sku: "MUG-0001", quantity: 1, unitPrice: 1250, ...changes }],
});

describe("the body of a new order", () => {
  const refused = [
    ["no address", anOrder({ shipTo: undefined }), "/shipTo", /required/],
    ["no lines", anOrder({ lines: [] }), "/lines", /fewer than 1/],
    ["an unknown property", anOrder({ discount: 100 }), "", /unknown: discount/],
    ["an address that is none", anOrder({ email: "ada" }), "/email", /format "email"/],
    ["a day that does not exist", anOrder({ deliverOn: "2026-02-30" }), "/deliverOn", /"date"/],
    ["a quantity of 0", line({ quantity: 0 }), "/lines/0/quantity", />= 1/],
    ["a quantity as text", line({ quantity: "1" }), "/lines/0/quantity", /integer/],
    ["a broken cent", line({ unitPrice: 12.5 }), "/lines/0/unitPrice", /integer/],
    [
      "a country by its name, in the schema that new-order.json refers to",
      anOrder({ shipTo: { ...anOrder().shipTo, country: "England" } }),
      "/shipTo/country",
      /pattern/,
    ],
  ];
  for (const [what, body, path, message] of refused) {
    test(`is refused with ${what}`, async (t) => {
      const call = await api(t);
      const res = await call("POST", "/orders", body);
      assert.equal(res.status, 422);
      assert.match(res.headers.get("content-type"), /^application\/problem\+json/);
      assert.deepEqual(res.body.errors.map((e) => e.path), [path]);
      assert.match(res.body.errors[0].message, message);
      assert.equal((await call("GET", "/orders")).body.total, 0, "nothing was kept");
    });
  }

  test("is told everything that is wrong at once", async (t) => {
    const call = await api(t);
    const res = await call("POST", "/orders", anOrder({ email: 7, currency: "XXX" }));
    assert.deepEqual(res.body.errors.map((e) => e.path).sort(), ["/currency", "/email"]);
  });
});

describe("a change of status", () => {
  for (const [what, change, path] of [
    ["shipped without a tracking code", { status: "shipped" }, "/trackingCode"],
    ["paid with a tracking code", { status: "paid", trackingCode: "JD014600003" }, "/trackingCode"],
    ["a status nobody may ask for", { status: "placed" }, "/status"],
  ]) {
    test(`is refused: ${what}`, async (t) => {
      const call = await api(t);
      const { id } = (await call("POST", "/orders", anOrder())).body;
      const res = await call("PATCH", `/orders/${id}`, change);
      assert.equal(res.status, 422);
      assert.deepEqual(res.body.errors.map((e) => e.path), [path]);
    });
  }
});

describe("the query of the list", () => {
  for (const query of ["limit=0", "limit=ten", "limit=101", "status=lost", "page=2"]) {
    test(`is refused: ${query}`, async (t) => {
      const call = await api(t);
      assert.equal((await call("GET", `/orders?${query}`)).status, 422);
    });
  }
});

describe("what is no valid request at all", () => {
  test("a body that is no JSON", async (t) => {
    const call = await api(t);
    assert.equal((await call("POST", "/orders", '{"email":')).status, 400);
  });

  test("a form", async (t) => {
    const call = await api(t);
    const form = { "content-type": "application/x-www-form-urlencoded" };
    assert.equal((await call("POST", "/orders", "email=ada", form)).status, 415);
  });

  test("a body over the limit", async (t) => {
    const call = await api(t);
    assert.equal((await call("POST", "/orders", anOrder({ email: "a".repeat(70_000) }))).status, 413);
  });

  test("an order and a path that are not there", async (t) => {
    const call = await api(t);
    assert.equal((await call("GET", "/orders/none")).status, 404);
    assert.match((await call("GET", "/nothing")).body.title, /GET \/nothing/);
  });
});

test("an error of our own is logged and not told", async (t) => {
  const logged = [];
  const orders = { list: async () => { throw new Error("password=hunter2"); } };
  const call = await api(t, { orders, log: { error: (err) => logged.push(err.message) } });

  const res = await call("GET", "/orders");
  assert.equal(res.status, 500);
  assert.deepEqual(res.body, { status: 500, title: "Internal error" });
  assert.deepEqual(logged, ["password=hunter2"]);
});
