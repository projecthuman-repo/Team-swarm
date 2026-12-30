import { Injectable } from '@nestjs/common';
import { DataSource, IsNull } from 'typeorm';
import { EventStream } from './event-stream.js';
import { OutboxMessage } from './outbox-message.entity.js';

const RELAY_LOCK = 4_157_001; // any number, as long as nothing else here locks it

@Injectable()
export class OutboxRelay {
  constructor(
    private readonly dataSource: DataSource,
    private readonly stream: EventStream,
  ) {}

  /** Publishes what waits, the oldest first. Resolves to how many events that were. */
  async publishPending(): Promise<number> {
    let count = 0;
    while (await this.publishNext()) count += 1;
    return count;
  }

  /**
   * A message is marked only once the stream has it. Whoever dies in between leaves it to
   * the next, and the stream drops the second one by its id.
   */
  private publishNext(): Promise<boolean> {
    return this.dataSource.transaction(async (tx) => {
      // one relay at a time keeps the order; the lock ends with the transaction
      await tx.query('SELECT pg_advisory_xact_lock($1)', [RELAY_LOCK]);
      const message = await tx.findOne(OutboxMessage, {
        where: { sentAt: IsNull() },
        order: { position: 'ASC' },
      });
      if (!message) return false;
      await this.stream.publish(message);
      await tx.update(OutboxMessage, message.id, { sentAt: new Date() });
      return true;
    });
  }
}
