import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { OrdersService } from './support/orders-service.js';

const tea = (quantity: number) => ({
  customerId: 'ada',
  lines: [{ sku: 'tea', quantity, unitPriceCents: 450 }],
});

describe('orders over HTTP', () => {
  let service: OrdersService;

  beforeEach(async () => {
    service = await OrdersService.start();
    await service.stock('tea', 10);
  });

  afterEach(() => service?.stop());

  it('takes an order, and the goods out of stock', async () => {
    const { body } = await service.http
      .post('/orders')
      .send(tea(3))
      .expect(201);

    expect(body).toMatchObject(tea(3));
    expect(await service.onHand('tea')).toBe(7);
    await service.http.get(`/orders/${body.id}`).expect(200, body);
  });

  it('sells the last ones once', async () => {
    const answers = await Promise.all(
      [6, 6, 6].map((quantity) =>
        service.http.post('/orders').send(tea(quantity)),
      ),
    );

    expect(answers.map(({ status }) => status).toSorted()).toEqual([
      201, 409, 409,
    ]);
    expect(await service.onHand('tea')).toBe(4);
  });

  it.each([
    ['nothing', {}],
    ['no lines', { customerId: 'ada', lines: [] }],
    ['a line of nothing', tea(0)],
    ['half a tea', tea(0.5)],
    [
      'the same goods in two lines',
      { customerId: 'ada', lines: [...tea(1).lines, ...tea(2).lines] },
    ],
    ['what it does not know', { ...tea(1), discount: 100 }],
  ])('refuses %s', async (_what, body) => {
    await service.http.post('/orders').send(body).expect(400);
    expect(await service.count('orders')).toBe(0);
  });

  it('knows only the orders there are', async () => {
    await service.http
      .get('/orders/0b7e3c1e-6a0f-4d0e-9a53-0d6f7a3f5c11')
      .expect(404);
    await service.http.get('/orders/latest').expect(400);
  });

  it('has a migration for all that the entities say', async () => {
    const { upQueries } = await service.database.driver
      .createSchemaBuilder()
      .log();
    expect(upQueries.map(({ query }) => query)).toEqual([]);
  });
});
