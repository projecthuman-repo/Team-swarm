import { Module } from '@nestjs/common';
import { ConfigModule } from '@nestjs/config';
import { DatabaseModule } from './database/database.module.js';
import { EventStream } from './outbox/event-stream.js';
import { OutboxRelay } from './outbox/outbox-relay.js';

@Module({
  imports: [ConfigModule.forRoot(), DatabaseModule],
  providers: [EventStream, OutboxRelay],
})
export class RelayModule {}
