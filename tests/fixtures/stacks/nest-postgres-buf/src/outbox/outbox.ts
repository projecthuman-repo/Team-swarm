import { Injectable } from '@nestjs/common';
import type { EntityManager } from 'typeorm';
import { OutboxMessage } from './outbox-message.entity.js';
import type { NewOutboxMessage } from './outbox-message.entity.js';

@Injectable()
export class Outbox {
  /** `tx` is the transaction that makes the event true: they are written together. */
  async record(tx: EntityManager, message: NewOutboxMessage): Promise<void> {
    await tx.insert(OutboxMessage, message);
  }
}
