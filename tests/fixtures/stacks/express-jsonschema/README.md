# orders-api

A small orders service: Express 5, JavaScript modules, and a JSON Schema for everything that
comes in. It is a fixture of the swarm (the stack shape `express-jsonschema`) and built as a
service of its kind is.

| | |
|---|---|
| `schemas/*.json` | what a body or a query may be (JSON Schema 2020-12), one file each |
| `src/validate.js` | compiles them with Ajv, once, and gives a middleware for each |
| `src/orders.js` | amounts and the way of an order; kept in memory |
| `src/problems.js` | every error as `application/problem+json` |
| `src/app.js`, `src/server.js` | the application, and the port it listens on |

```
POST  /orders        201, or 422 with every error and its path
GET   /orders        ?status= &limit= &offset=
GET   /orders/:id
PATCH /orders/:id    {"status": "shipped", "trackingCode": "…"}, or 409 when it cannot
```

## Running and checking it

```
npm ci
npm start            # PORT, or 3000
npm test             # node --test: over HTTP, each test on a free port of its own
npm run lint
```

The tests need neither a network nor a service beside them. They run with Node's own runner,
which takes JavaScript modules as they are; Jest would need its experimental switch for them.
