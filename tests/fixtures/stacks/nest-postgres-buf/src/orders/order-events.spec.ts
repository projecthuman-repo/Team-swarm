import { fromBinary } from '@bufbuild/protobuf';
import { timestampDate } from '@bufbuild/protobuf/wkt';
import { describe, expect, it } from 'vitest';
import { OrderEventSchema } from '../gen/orders/v1/events_pb.js';
import { orderPlaced } from './order-events.js';
import { Order } from './order.entity.js';
import type { OrderLine } from './order.entity.js';

function order(...lines: OrderLine[]): Order {
  return Object.assign(new Order(), {
    id: '0b7e3c1e-6a0f-4d0e-9a53-0d6f7a3f5c11',
    customerId: 'ada',
    lines,
    placedAt: new Date('2026-12-01T09:30:00.250Z'),
  });
}

describe('orderPlaced', () => {
  it('says who ordered what, when and for how much', () => {
    const message = orderPlaced(
      order(
        { sku: 'tea', quantity: 3, unitPriceCents: 450 },
        { sku: 'pot', quantity: 1, unitPriceCents: 2999 },
      ),
    );
    const read = fromBinary(OrderEventSchema, message.payload);

    expect(message.subject).toBe('placed');
    expect(read.eventId).toBe(message.id);
    expect(read.orderId).toBe('0b7e3c1e-6a0f-4d0e-9a53-0d6f7a3f5c11');
    expect(timestampDate(read.occurredAt!)).toEqual(
      new Date('2026-12-01T09:30:00.250Z'),
    );
    expect(read.event).toMatchObject({
      case: 'placed',
      value: {
        customerId: 'ada',
        lines: [
          { sku: 'tea', quantity: 3, unitPriceCents: 450n },
          { sku: 'pot', quantity: 1, unitPriceCents: 2999n },
        ],
        totalCents: 4349n,
      },
    });
  });

  it('counts sums that no 32 bits hold', () => {
    const message = orderPlaced(
      order({ sku: 'crane', quantity: 1_000, unitPriceCents: 100_000_000 }),
    );
    expect(fromBinary(OrderEventSchema, message.payload)).toMatchObject({
      event: { value: { totalCents: 100_000_000_000n } },
    });
  });

  it('gives every event an id of its own', () => {
    const line = { sku: 'tea', quantity: 1, unitPriceCents: 450 };
    expect(orderPlaced(order(line)).id).not.toBe(orderPlaced(order(line)).id);
  });
});
