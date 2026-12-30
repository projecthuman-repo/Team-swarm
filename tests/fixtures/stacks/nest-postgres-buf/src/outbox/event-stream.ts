import {
  jetstream,
  JetStreamApiCodes,
  JetStreamApiError,
  jetstreamManager,
} from '@nats-io/jetstream';
import { connect, nanos } from '@nats-io/transport-node';
import type { NatsConnection } from '@nats-io/transport-node';
import { Injectable } from '@nestjs/common';
import type { OnApplicationShutdown, OnModuleInit } from '@nestjs/common';
import { ConfigService } from '@nestjs/config';
import type { NewOutboxMessage } from './outbox-message.entity.js';

const HOUR_MS = 60 * 60 * 1000;

/** The JetStream stream of the events: <stream>.<subject>, one stream for each environment. */
@Injectable()
export class EventStream implements OnModuleInit, OnApplicationShutdown {
  private readonly url: string;
  private readonly name: string;
  private connection?: NatsConnection;

  constructor(config: ConfigService) {
    this.url = config.getOrThrow<string>('NATS_URL');
    this.name = config.get<string>('EVENTS_STREAM', 'orders');
  }

  async onModuleInit(): Promise<void> {
    this.connection = await connect({
      servers: this.url,
      name: 'orders relay',
    });
    await this.ensure();
  }

  async onApplicationShutdown(): Promise<void> {
    await this.connection?.drain();
  }

  /** Makes the stream, unless there is one: its settings are then the operator's. */
  async ensure(): Promise<void> {
    const { streams } = await jetstreamManager(this.connected());
    try {
      await streams.info(this.name);
    } catch (error) {
      if (!isNotFound(error)) throw error;
      await streams.add({
        name: this.name,
        subjects: [`${this.name}.>`],
        // how long a message id is remembered, so how long a relay may be gone
        // between publishing and marking without the event coming twice
        duplicate_window: nanos(HOUR_MS),
      });
    }
  }

  /** Resolves once the stream has the message, also when it had it before. */
  async publish({ id, subject, payload }: NewOutboxMessage): Promise<void> {
    await jetstream(this.connected()).publish(
      `${this.name}.${subject}`,
      payload,
      { msgID: id },
    );
  }

  private connected(): NatsConnection {
    if (!this.connection) throw new Error('not connected to NATS yet');
    return this.connection;
  }
}

function isNotFound(error: unknown): boolean {
  return (
    error instanceof JetStreamApiError &&
    error.code === JetStreamApiCodes.StreamNotFound
  );
}
