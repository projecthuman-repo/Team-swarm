import { randomBytes } from 'node:crypto';
import { fromBinary } from '@bufbuild/protobuf';
import { jetstreamManager } from '@nats-io/jetstream';
import type { JetStreamManager } from '@nats-io/jetstream';
import { connect } from '@nats-io/transport-node';
import type { NatsConnection } from '@nats-io/transport-node';
import type { INestApplication } from '@nestjs/common';
import { Test } from '@nestjs/testing';
import { Client } from 'pg';
import request from 'supertest';
import type { App } from 'supertest/types.js';
import { DataSource } from 'typeorm';
import { vi } from 'vitest';
import { AppModule } from '../../src/app.module.js';
import { OrderEventSchema } from '../../src/gen/orders/v1/events_pb.js';
import type { OrderEvent } from '../../src/gen/orders/v1/events_pb.js';
import { OutboxRelay } from '../../src/outbox/outbox-relay.js';
import { RelayModule } from '../../src/relay.module.js';

function setting(name: string): string {
  const value = process.env[name];
  if (!value) throw new Error(`${name} is not set: see .env.example`);
  return value;
}

/**
 * The HTTP service and its relay on the real Postgres and NATS, with a database and a stream
 * made for one test and gone after it: whatever else is on those servers is left alone.
 */
export class OrdersService {
  private constructor(
    readonly name: string,
    readonly app: INestApplication<App>,
    readonly streams: JetStreamManager['streams'],
    private readonly server: Client,
    private readonly nats: NatsConnection,
  ) {}

  static async start(): Promise<OrdersService> {
    const name = `orders_test_${randomBytes(6).toString('hex')}`;
    const url = new URL(setting('DATABASE_URL'));
    const server = new Client({ connectionString: url.href });
    await server.connect();
    await server.query(`CREATE DATABASE ${name}`);
    url.pathname = name;
    vi.stubEnv('DATABASE_URL', url.href);
    vi.stubEnv('EVENTS_STREAM', name);

    const modules = await Test.createTestingModule({
      imports: [AppModule, RelayModule],
    }).compile();
    const app = modules.createNestApplication<INestApplication<App>>();
    await app.get(DataSource).runMigrations();
    await app.init();
    vi.unstubAllEnvs();

    const nats = await connect({ servers: setting('NATS_URL') });
    const { streams } = await jetstreamManager(nats);
    return new OrdersService(name, app, streams, server, nats);
  }

  async stop(): Promise<void> {
    await this.app.close();
    await this.streams.delete(this.name);
    await this.nats.close();
    await this.server.query(`DROP DATABASE ${this.name} WITH (FORCE)`);
    await this.server.end();
  }

  get http() {
    return request(this.app.getHttpServer());
  }

  get relay(): OutboxRelay {
    return this.app.get(OutboxRelay);
  }

  get database(): DataSource {
    return this.app.get(DataSource);
  }

  async count(table: 'orders' | 'outbox'): Promise<number> {
    const rows = await this.database.query<{ count: number }[]>(
      `SELECT count(*)::int FROM ${table}`,
    );
    return rows[0]!.count;
  }

  async stock(sku: string, onHand: number): Promise<void> {
    await this.http.put(`/stock/${sku}`).send({ onHand }).expect(200);
  }

  async onHand(sku: string): Promise<number | undefined> {
    const rows = await this.database.query<{ on_hand: number }[]>(
      'SELECT on_hand FROM stock WHERE sku = $1',
      [sku],
    );
    return rows[0]?.on_hand;
  }

  /** Every event on the stream, in its order. */
  async published(): Promise<OrderEvent[]> {
    const { state } = await this.streams.info(this.name);
    const events: OrderEvent[] = [];
    for (let seq = state.first_seq; events.length < state.messages; seq += 1) {
      const message = await this.streams.getMessage(this.name, { seq });
      events.push(fromBinary(OrderEventSchema, message!.data));
    }
    return events;
  }

  /** Ends the relay's connection to Postgres while it waits for a lock. -> whether it did */
  async killWaiting(): Promise<boolean> {
    const { rowCount } = await this.server.query(
      `SELECT pg_terminate_backend(pid) FROM pg_stat_activity
       WHERE datname = $1 AND wait_event_type = 'Lock'`,
      [this.name],
    );
    return rowCount === 1;
  }
}
