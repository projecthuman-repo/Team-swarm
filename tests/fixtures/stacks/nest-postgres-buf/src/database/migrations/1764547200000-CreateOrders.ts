import type { MigrationInterface, QueryRunner } from 'typeorm';

export class CreateOrders1764547200000 implements MigrationInterface {
  async up(queryRunner: QueryRunner): Promise<void> {
    await queryRunner.query(`
      CREATE TABLE orders (
        id uuid PRIMARY KEY,
        customer_id text NOT NULL,
        lines jsonb NOT NULL,
        placed_at timestamptz NOT NULL
      )`);
    await queryRunner.query(`
      CREATE TABLE stock (
        sku text PRIMARY KEY,
        on_hand integer NOT NULL
      )`);
    await queryRunner.query(`
      CREATE TABLE outbox (
        id uuid PRIMARY KEY,
        position bigserial NOT NULL,
        subject text NOT NULL,
        payload bytea NOT NULL,
        sent_at timestamptz
      )`);
    // the relay asks for these twice a second, and they are few
    await queryRunner.query(`
      CREATE INDEX outbox_pending ON outbox (position) WHERE sent_at IS NULL`);
  }

  async down(queryRunner: QueryRunner): Promise<void> {
    await queryRunner.query('DROP TABLE outbox, stock, orders');
  }
}
