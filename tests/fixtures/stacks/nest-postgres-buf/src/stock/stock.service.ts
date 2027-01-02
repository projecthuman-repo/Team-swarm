import { ConflictException, Injectable } from '@nestjs/common';
import { DataSource, MoreThanOrEqual } from 'typeorm';
import type { EntityManager } from 'typeorm';
import { StockItem } from './stock-item.entity.js';

@Injectable()
export class StockService {
  constructor(private readonly dataSource: DataSource) {}

  async count(sku: string, onHand: number): Promise<StockItem> {
    const item = { sku, onHand };
    await this.dataSource.manager.upsert(StockItem, item, ['sku']);
    return item;
  }

  /** Takes goods out of stock in the caller's transaction, or refuses. */
  async take(tx: EntityManager, sku: string, quantity: number): Promise<void> {
    const enough = { sku, onHand: MoreThanOrEqual(quantity) };
    const { affected } = await tx.decrement(
      StockItem,
      enough,
      'onHand',
      quantity,
    );
    if (!affected) throw new ConflictException(`not enough ${sku} in stock`);
  }
}
