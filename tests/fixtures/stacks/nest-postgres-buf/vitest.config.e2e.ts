import { defineConfig } from 'vitest/config';

// These need a Postgres and a NATS with JetStream: DATABASE_URL and NATS_URL
export default defineConfig({
  test: {
    include: ['test/**/*.e2e-spec.ts'],
    testTimeout: 20_000,
    hookTimeout: 60_000,
  },
});
