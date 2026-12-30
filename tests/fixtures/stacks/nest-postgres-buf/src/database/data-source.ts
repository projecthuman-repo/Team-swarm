import { DataSource } from 'typeorm';
import type { DataSourceOptions } from 'typeorm';
import { Order } from '../orders/order.entity.js';
import { OutboxMessage } from '../outbox/outbox-message.entity.js';
import { StockItem } from '../stock/stock-item.entity.js';
import { CreateOrders1764547200000 } from './migrations/1764547200000-CreateOrders.js';

export function dataSourceOptions(url: string): DataSourceOptions {
  return {
    type: 'postgres',
    url,
    entities: [Order, OutboxMessage, StockItem],
    migrations: [CreateOrders1764547200000],
  };
}

/** For TypeORM's command line: npm run migrate */
export default new DataSource(
  dataSourceOptions(process.env.DATABASE_URL ?? ''),
);
