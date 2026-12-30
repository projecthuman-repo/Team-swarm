import express from "express";

import { Orders } from "./orders.js";
import { notFound, problems } from "./problems.js";
import { ordersRouter } from "./routes/orders.js";

/** The application without a port: the server listens with it, and so do the tests. */
export function createApp({ orders = new Orders(), log = console } = {}) {
  const app = express();
  app.disable("x-powered-by");
  app.use(express.json({ limit: "64kb" }));

  app.get("/health", (_req, res) => {
    res.json({ status: "ok" });
  });
  app.use("/orders", ordersRouter(orders));

  app.use(notFound);
  app.use(problems(log));
  return app;
}
