import { cloudflareTest } from "@cloudflare/vitest-plugin";
import { defineConfig } from "vitest/config";

export default defineConfig({
  // the tests run inside workerd, with the bindings of wrangler.jsonc
  plugins: [cloudflareTest({ wrangler: { configPath: "./wrangler.jsonc" } })],
});
