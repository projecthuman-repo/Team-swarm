// The two Node built-ins the tests use, declared here so that TypeScript is
// the fixture's only dependency (no @types/node).
declare module "node:test" {
  export function test(name: string, fn: () => void | Promise<void>): void;
}

declare module "node:assert" {
  export function strictEqual<T>(actual: unknown, expected: T, message?: string): asserts actual is T;
}
