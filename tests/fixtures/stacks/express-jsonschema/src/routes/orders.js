import { Router } from "express";

import { body, query } from "../validate.js";

/** `orders` may answer at once or with a promise: what it rejects, Express 5 hands on. */
export function ordersRouter(orders) {
  const router = Router();

  router.get("/", query("order-query.json"), async (_req, res) => {
    res.json(await orders.list(res.locals.query));
  });

  router.post("/", body("new-order.json"), async (req, res) => {
    const order = await orders.place(req.body);
    res.status(201).location(`${req.baseUrl}/${order.id}`).json(order);
  });

  router.get("/:id", async (req, res) => {
    res.json(await orders.get(req.params.id));
  });

  router.patch("/:id", body("status-change.json"), async (req, res) => {
    res.json(await orders.change(req.params.id, req.body));
  });

  return router;
}
