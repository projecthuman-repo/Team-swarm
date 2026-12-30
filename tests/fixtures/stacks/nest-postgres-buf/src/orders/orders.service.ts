import { randomUUID } from 'node:crypto';
import { Injectable, NotFoundException } from '@nestjs/common';
import { DataSource } from 'typeorm';
import { Outbox } from '../outbox/outbox.js';
import { StockService } from '../stock/stock.service.js';
import { orderPlaced } from './order-events.js';
import { Order } from './order.entity.js';
import type { PlaceOrderDto } from './place-order.dto.js';

@Injectable()
export class OrdersService {
  constructor(
    private readonly dataSource: DataSource,
    private readonly outbox: Outbox,
    private readonly stock: StockService,
  ) {}

  /** The order, its event and the goods it takes out of stock: all of it, or nothing. */
  async place({ customerId, lines }: PlaceOrderDto): Promise<Order> {
    return this.dataSource.transaction(async (tx) => {
      const order = await tx.save(Order, {
        id: randomUUID(),
        customerId,
        lines,
        placedAt: new Date(),
      });
      await this.outbox.record(tx, orderPlaced(order));
      // always in the same order, so that two orders never wait for each other
      const taken = lines.toSorted((a, b) => (a.sku < b.sku ? -1 : 1));
      for (const line of taken) {
        await this.stock.take(tx, line.sku, line.quantity);
      }
      return order;
    });
  }

  async find(id: string): Promise<Order> {
    const order = await this.dataSource.manager.findOneBy(Order, { id });
    if (!order) throw new NotFoundException(`no order ${id}`);
    return order;
  }
}
