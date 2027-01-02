import { createApp } from "./app.js";

const port = Number(process.env.PORT ?? 3000);

const server = createApp().listen(port, (err) => {
  if (err) throw err; // Express 5 hands over what went wrong, a port in use among them
  console.log(`orders-api on port ${server.address().port}`);
});

for (const signal of ["SIGINT", "SIGTERM"]) {
  process.once(signal, () => server.close());
}
