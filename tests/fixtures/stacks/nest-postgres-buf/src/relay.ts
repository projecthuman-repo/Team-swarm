import { setTimeout as sleep } from 'node:timers/promises';
import { Logger } from '@nestjs/common';
import { NestFactory } from '@nestjs/core';
import { OutboxRelay } from './outbox/outbox-relay.js';
import { RelayModule } from './relay.module.js';

const POLL_MS = 500;

const app = await NestFactory.createApplicationContext(RelayModule);
const relay = app.get(OutboxRelay);
const logger = new Logger('Relay');
const stop = new AbortController();
for (const signal of ['SIGINT', 'SIGTERM'] as const) {
  process.once(signal, () => stop.abort());
}

while (!stop.signal.aborted) {
  try {
    const count = await relay.publishPending();
    if (count > 0) logger.log(`published ${count}`);
  } catch (error) {
    logger.error('will try again', error); // what is not marked is still there
  }
  await sleep(POLL_MS, undefined, { signal: stop.signal }).catch(() => {});
}
await app.close();
