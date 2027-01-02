import assert from "node:assert/strict";
import { describe, test } from "node:test";

import { amounts, Orders } from "../src/orders.js";
import { anOrder, api } from "./support/api.js";

describe("placing an order", () => {
  test("answers with the order, its amounts and where it is", async (t) => {
    const orders = new Orders({ now: () => new Date("2026-03-01T09:30:00Z") });
    const call = await api(t, { orders });

    const placed = await call("POST", "/orders", anOrder());
    assert.equal(placed.status, 201);
    assert.equal(placed.headers.get("location"), `/orders/${placed.body.id}`);
    assert.equal(placed.body.status, "placed");
    assert.equal(placed.body.placedAt, "2026-03-01T09:30:00.000Z");
    assert.deepEqual(placed.body.amounts, { goods: 3399, shipping: 495, total: 3894 });

    const read = await call("GET", placed.headers.get("location"));
    assert.equal(read.status, 200);
    assert.deepEqual(read.body, placed.body);
  });

  test("ships free from 100.00 on", () => {
    const goods = (unitPrice) => amounts([{ sku: "LMP-0007", quantity: 1, unitPrice }]);
    assert.deepEqual(goods(9_999), { goods: 9_999, shipping: 495, total: 10_494 });
    assert.deepEqual(goods(10_000), { goods: 10_000, shipping: 0, total: 10_000 });
  });

  test("refuses the same article on two lines", async (t) => {
    const call = await api(t);
    const line = { sku: "MUG-0001", quantity: 1, unitPrice: 1250 };
    const res = await call("POST", "/orders", anOrder({ lines: [line, line] }));
    assert.equal(res.status, 422);
    assert.equal(res.body.errors[0].path, "/lines");
  });
});

describe("the status of an order", () => {
  test("goes from placed over paid to shipped", async (t) => {
    const call = await api(t);
    const { id } = (await call("POST", "/orders", anOrder())).body;

    assert.equal((await call("PATCH", `/orders/${id}`, { status: "paid" })).body.status, "paid");
    const shipped = await call("PATCH", `/orders/${id}`, {
      status: "shipped",
      trackingCode: "JD014600003",
    });
    assert.equal(shipped.status, 200);
    assert.equal(shipped.body.trackingCode, "JD014600003");
    assert.equal((await call("GET", `/orders/${id}`)).body.status, "shipped");
  });

  test("skips no step, and stays as it was", async (t) => {
    const call = await api(t);
    const { id } = (await call("POST", "/orders", anOrder())).body;

    const res = await call("PATCH", `/orders/${id}`, {
      status: "shipped",
      trackingCode: "JD014600003",
    });
    assert.equal(res.status, 409);
    assert.match(res.body.title, /placed cannot become shipped/);
    assert.equal((await call("GET", `/orders/${id}`)).body.status, "placed");
  });

  test("is final once the order is cancelled", async (t) => {
    const call = await api(t);
    const { id } = (await call("POST", "/orders", anOrder())).body;

    assert.equal((await call("PATCH", `/orders/${id}`, { status: "cancelled" })).status, 200);
    assert.equal((await call("PATCH", `/orders/${id}`, { status: "paid" })).status, 409);
  });
});

test("the list has a status to look for, and pages", async (t) => {
  const call = await api(t);
  const ids = [];
  for (const email of ["a@example.com", "b@example.com", "c@example.com"]) {
    ids.push((await call("POST", "/orders", anOrder({ email }))).body.id);
  }
  await call("PATCH", `/orders/${ids[1]}`, { status: "paid" });

  const paid = await call("GET", "/orders?status=paid");
  assert.deepEqual(paid.body.orders.map((o) => o.id), [ids[1]]);
  assert.equal(paid.body.total, 1);

  const second = await call("GET", "/orders?limit=2&offset=1");
  assert.deepEqual(second.body.orders.map((o) => o.id), ids.slice(1));
  assert.equal(second.body.total, 3);
});
