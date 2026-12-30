# orders

Takes orders over HTTP and tells of each on NATS. NestJS 12, TypeORM on PostgreSQL 16, Protobuf
with buf, and a transactional outbox. It is a fixture of the swarm (the stack shape
`nest-postgres-buf`) and built as a service of its kind is.

| | |
|---|---|
| `PUT /stock/:sku` | `{"onHand": 10}` |
| `POST /orders` | `{"customerId": "ada", "lines": [{"sku": "tea", "quantity": 2, "unitPriceCents": 450}]}`; 409 when there is not enough in stock |
| `GET /orders/:id` | |

## How an event gets out

1. `OrdersService` writes the order, takes the goods out of stock and writes the event to
   `outbox`, in one transaction (`src/orders/orders.service.ts`). The HTTP service never speaks
   to NATS.
2. The relay, a process of its own (`src/relay.ts`), publishes what is not marked as sent, the
   oldest first, and marks it once the stream has it (`src/outbox/outbox-relay.ts`).
3. A relay that dies in between publishes the event again. It has the same message id, so
   JetStream drops it, within an hour (`duplicate_window`). After a longer stop an event can come
   twice: a consumer that must not count it twice looks at `event_id`.

An event is an `orders.v1.OrderEvent` (`proto/orders/v1/events.proto`) on the subject
`<EVENTS_STREAM>.<what happened>`, as in `orders.placed`. `src/gen/` is generated and committed:
`npm run generate` after a change of a proto file ([buf](https://buf.build/docs/cli/installation/)
has to be on the `PATH`; the plugin is a package from npm, so it asks no registry).

## Running and checking it

```sh
npm ci
docker compose up -d && cp .env.example .env && set -a && . ./.env && set +a
npm run build && npm run migrate
npm start                  # and `npm run start:relay` beside it

npx tsc --noEmit
npm run lint
npm test                   # beside the code, without any service
npm run test:e2e           # with the Postgres and the NATS of DATABASE_URL and NATS_URL
buf lint && buf build -o /dev/null
```

Each end-to-end test makes a database and a stream of its own and takes them away again, so the
user in `DATABASE_URL` has to be allowed to create databases.
