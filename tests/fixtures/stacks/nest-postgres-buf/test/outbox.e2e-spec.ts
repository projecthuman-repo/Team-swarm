import { Client } from 'pg';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { EventStream } from '../src/outbox/event-stream.js';
import { OrdersService } from './support/orders-service.js';

const line = (sku: string, quantity: number) => ({
  sku,
  quantity,
  unitPriceCents: 450,
});

describe('the outbox', () => {
  let service: OrdersService;

  beforeEach(async () => {
    service = await OrdersService.start();
    await service.stock('tea', 100);
    await service.stock('pot', 1);
  });

  afterEach(() => service?.stop());

  const order = (...lines: ReturnType<typeof line>[]) =>
    service.http.post('/orders').send({ customerId: 'ada', lines });

  it('publishes the event of an order, once', async () => {
    const { body } = await order(line('tea', 2)).expect(201);
    expect(await service.published()).toEqual([]);

    expect(await service.relay.publishPending()).toBe(1);
    expect(await service.relay.publishPending()).toBe(0);

    expect(await service.published()).toMatchObject([
      {
        orderId: body.id,
        event: {
          case: 'placed',
          value: { customerId: 'ada', totalCents: 900n },
        },
      },
    ]);
  });

  it('publishes nothing when the transaction rolls back', async () => {
    // the second line is refused when the order, its event and the first are written
    await order(line('pot', 1), line('tea', 101)).expect(409);

    expect(await service.count('orders')).toBe(0);
    expect(await service.onHand('pot')).toBe(1);
    expect(await service.relay.publishPending()).toBe(0);
    expect(await service.published()).toEqual([]);
  });

  it('takes no order when its event cannot be written', async () => {
    await service.database.query('ALTER TABLE outbox RENAME TO elsewhere');
    service.app.useLogger(false); // it would log the error it is meant to have

    await order(line('tea', 1)).expect(500);

    expect(await service.count('orders')).toBe(0);
    expect(await service.onHand('tea')).toBe(100);
  });

  it('publishes once when the relay dies between publishing and marking', async () => {
    await order(line('tea', 1)).expect(201);
    // somebody else holds the row: the relay can read and publish it, but not mark it
    const holder = new Client({ connectionString: databaseUrl(service.name) });
    await holder.connect();
    try {
      await holder.query('BEGIN');
      await holder.query('SELECT id FROM outbox FOR UPDATE');

      const end = service.relay.publishPending().catch((error: Error) => error);
      await vi.waitFor(
        async () => expect(await service.published()).toHaveLength(1),
        { timeout: 10_000 },
      );
      await vi.waitFor(
        async () => expect(await service.killWaiting()).toBe(true),
        { timeout: 10_000 },
      );
      expect(await end).toBeInstanceOf(Error);
    } finally {
      await holder.end();
    }

    expect(await service.relay.publishPending()).toBe(1); // it was not marked
    expect(await service.published()).toHaveLength(1); // and is there once
  });

  it('keeps an event that the stream did not take', async () => {
    await order(line('tea', 1)).expect(201);
    await service.streams.delete(service.name);
    await expect(service.relay.publishPending()).rejects.toThrow();

    await service.app.get(EventStream).ensure();

    expect(await service.relay.publishPending()).toBe(1);
    expect(await service.published()).toHaveLength(1);
  });

  it('keeps the order of the events with two relays at work', async () => {
    const ids: string[] = [];
    for (let i = 0; i < 12; i += 1) {
      const { body } = await order(line('tea', 1)).expect(201);
      ids.push(body.id);
    }

    const counts = await Promise.all([
      service.relay.publishPending(),
      service.relay.publishPending(),
    ]);

    expect(counts[0]! + counts[1]!).toBe(12);
    const published = await service.published();
    expect(published.map(({ orderId }) => orderId)).toEqual(ids);
  });
});

function databaseUrl(name: string): string {
  const url = new URL(process.env.DATABASE_URL!);
  url.pathname = name;
  return url.href;
}
