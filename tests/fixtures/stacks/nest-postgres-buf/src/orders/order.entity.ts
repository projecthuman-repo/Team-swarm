import { Column, Entity, PrimaryColumn } from 'typeorm';

export interface OrderLine {
  sku: string;
  quantity: number;
  unitPriceCents: number;
}

@Entity('orders')
export class Order {
  @PrimaryColumn('uuid')
  id: string;

  @Column('text', { name: 'customer_id' })
  customerId: string;

  @Column('jsonb')
  lines: OrderLine[];

  @Column('timestamptz', { name: 'placed_at' })
  placedAt: Date;
}
