import { randomUUID } from "node:crypto";

import { Problem } from "./problems.js";

const NEXT = {
  placed: ["paid", "cancelled"],
  paid: ["shipped", "cancelled"],
  shipped: [],
  cancelled: [],
};

const FREE_SHIPPING_FROM = 10_000; // in the smallest unit of the currency, as every amount
const SHIPPING = 495;

export function amounts(lines) {
  const goods = lines.reduce((sum, line) => sum + line.quantity * line.unitPrice, 0);
  const shipping = goods >= FREE_SHIPPING_FROM ? 0 : SHIPPING;
  return { goods, shipping, total: goods + shipping };
}

/** The orders, in memory: what a database would keep is one Map, newest last. */
export class Orders {
  #orders = new Map();
  #now;

  constructor({ now = () => new Date() } = {}) {
    this.#now = now;
  }

  place(request) {
    const skus = new Set(request.lines.map((line) => line.sku));
    if (skus.size !== request.lines.length) {
      throw new Problem(422, "The body is not valid", {
        errors: [{ path: "/lines", message: "each sku once: add up its quantities" }],
      });
    }
    const order = {
      id: randomUUID(),
      status: "placed",
      placedAt: this.#now().toISOString(),
      ...request,
      amounts: amounts(request.lines),
    };
    this.#orders.set(order.id, order);
    return order;
  }

  get(id) {
    const order = this.#orders.get(id);
    if (!order) throw new Problem(404, "No such order");
    return order;
  }

  list({ status, limit, offset }) {
    const found = [...this.#orders.values()].filter((o) => !status || o.status === status);
    return { total: found.length, orders: found.slice(offset, offset + limit) };
  }

  change(id, { status, trackingCode }) {
    const order = this.get(id);
    if (!NEXT[order.status].includes(status)) {
      throw new Problem(409, `An order that is ${order.status} cannot become ${status}`);
    }
    const changed = { ...order, status, ...(trackingCode && { trackingCode }) };
    this.#orders.set(id, changed);
    return changed;
  }
}
