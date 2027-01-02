import { Column, Entity, Generated, Index, PrimaryColumn } from 'typeorm';

/** An event on its way out: written with what it tells of, published by the relay. */
@Entity('outbox')
export class OutboxMessage {
  /** Also the message's id on the stream, which takes each id once. */
  @PrimaryColumn('uuid')
  id: string;

  @Index('outbox_pending', { where: 'sent_at IS NULL' })
  @Column('bigint')
  @Generated('increment')
  position: string;

  @Column('text')
  subject: string;

  @Column('bytea')
  payload: Buffer;

  @Column('timestamptz', { name: 'sent_at', nullable: true })
  sentAt: Date | null;
}

export type NewOutboxMessage = Pick<
  OutboxMessage,
  'id' | 'subject' | 'payload'
>;
