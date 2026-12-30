import { Column, Entity, PrimaryColumn } from 'typeorm';

@Entity('stock')
export class StockItem {
  @PrimaryColumn('text')
  sku: string;

  @Column('integer', { name: 'on_hand' })
  onHand: number;
}
