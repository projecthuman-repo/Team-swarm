import { randomUUID } from 'node:crypto';
import { create, toBinary } from '@bufbuild/protobuf';
import type { MessageInitShape } from '@bufbuild/protobuf';
import { timestampFromDate } from '@bufbuild/protobuf/wkt';
import {
  OrderEventSchema,
  OrderPlacedSchema,
} from '../gen/orders/v1/events_pb.js';
import type { NewOutboxMessage } from '../outbox/outbox-message.entity.js';
import type { Order } from './order.entity.js';

type Happened = {
  case: 'placed';
  value: MessageInitShape<typeof OrderPlacedSchema>;
};

export function orderPlaced(order: Order): NewOutboxMessage {
  const { customerId, lines, placedAt } = order;
  return orderEvent(order.id, placedAt, {
    case: 'placed',
    value: {
      customerId,
      lines: lines.map(({ sku, quantity, unitPriceCents }) => ({
        sku,
        quantity,
        unitPriceCents: BigInt(unitPriceCents),
      })),
      totalCents: lines.reduce(
        (sum, line) =>
          sum + BigInt(line.quantity) * BigInt(line.unitPriceCents),
        0n,
      ),
    },
  });
}

function orderEvent(
  orderId: string,
  at: Date,
  event: Happened,
): NewOutboxMessage {
  const id = randomUUID();
  const message = create(OrderEventSchema, {
    eventId: id,
    orderId,
    occurredAt: timestampFromDate(at),
    event,
  });
  return {
    id,
    subject: event.case,
    payload: Buffer.from(toBinary(OrderEventSchema, message)),
  };
}
