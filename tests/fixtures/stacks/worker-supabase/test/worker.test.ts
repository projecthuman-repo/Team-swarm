import { env, exports } from "cloudflare:workers";
import { afterEach, describe, expect, it, vi } from "vitest";

const worker = exports.default;

/** Supabase's answer to the next request, and what it was asked. */
function supabaseAnswers(body: unknown, status = 200) {
  const asked = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const request = new Request(input, init);
    calls.push({
      url: request.url,
      apikey: request.headers.get("apikey"),
      authorization: request.headers.get("Authorization"),
      prefer: request.headers.get("Prefer"),
      body: await request.json(),
    });
    return Response.json(body, { status });
  });
  const calls: Record<string, unknown>[] = [];
  return { asked, calls };
}

const create = (body: unknown, headers: HeadersInit = { Authorization: "Bearer a.user.token" }) =>
  worker.fetch("https://sho.rt/links", { method: "POST", headers, body: JSON.stringify(body) });

afterEach(() => {
  vi.restoreAllMocks();
});

describe("POST /links", () => {
  const row = {
    id: 1,
    slug: "docs",
    target_url: "https://example.org/a?b=c",
    created_at: "2026-12-01T09:00:00+00:00",
  };

  it("writes the link as the caller, so that the policies apply", async () => {
    const { calls } = supabaseAnswers([row], 201);
    const response = await create({ url: "https://example.org/a?b=c", slug: "docs" });

    expect(response.status).toBe(201);
    expect(response.headers.get("Location")).toBe("https://sho.rt/docs");
    expect(await response.json()).toEqual({
      slug: "docs",
      url: "https://example.org/a?b=c",
      short: "https://sho.rt/docs",
      created_at: "2026-12-01T09:00:00+00:00",
    });
    expect(calls).toEqual([
      {
        url: `${env.SUPABASE_URL}/rest/v1/links?select=id,slug,target_url,created_at`,
        apikey: env.SUPABASE_PUBLISHABLE_KEY,
        authorization: "Bearer a.user.token",
        prefer: "return=representation",
        body: { slug: "docs", target_url: "https://example.org/a?b=c" },
      },
    ]);
  });

  it("asks for a sign-in before it asks Supabase", async () => {
    const { asked } = supabaseAnswers([row], 201);
    expect((await create({ url: "https://example.org" }, {})).status).toBe(401);
    expect(asked).not.toHaveBeenCalled();
  });

  it.each([
    ["no body", null],
    ["another scheme", { url: "javascript:alert(1)" }],
    ["a link to itself", { url: "https://sho.rt/docs" }],
    ["a reserved slug", { url: "https://example.org", slug: "links" }],
  ])("refuses %s", async (_what, body) => {
    const { asked } = supabaseAnswers([row], 201);
    expect((await create(body)).status).toBe(422);
    expect(asked).not.toHaveBeenCalled();
  });

  it("says that a slug is taken", async () => {
    supabaseAnswers({ code: "23505", message: "duplicate key value" }, 409);
    const response = await create({ url: "https://example.org", slug: "docs" });
    expect(response.status).toBe(409);
    expect(await response.json()).toEqual({ error: "docs is taken" });
  });

  it("tells a refused caller nothing of the database", async () => {
    supabaseAnswers({ code: "42501", message: "violates row-level security policy" }, 403);
    const response = await create({ url: "https://example.org" });
    expect(response.status).toBe(403);
    expect(await response.json()).toEqual({ error: "not allowed" });
  });
});

describe("GET /:slug", () => {
  it("sends the visitor on, and no cache keeps the answer", async () => {
    const { calls } = supabaseAnswers("https://example.org/a");
    const response = await worker.fetch("https://sho.rt/docs", {
      redirect: "manual",
      cf: { country: "CH" },
    });

    expect(response.status).toBe(302);
    expect(response.headers.get("Location")).toBe("https://example.org/a");
    expect(response.headers.get("Cache-Control")).toBe("no-store");
    expect(calls).toMatchObject([
      {
        url: `${env.SUPABASE_URL}/rest/v1/rpc/follow_link`,
        authorization: null,
        body: { p_slug: "docs", p_country: "CH" },
      },
    ]);
  });

  it("has no page for an unknown slug", async () => {
    supabaseAnswers(null);
    expect((await worker.fetch("https://sho.rt/nobody")).status).toBe(404);
  });

  it("does not ask for what cannot be a slug", async () => {
    const { asked } = supabaseAnswers("https://example.org/a");
    expect((await worker.fetch("https://sho.rt/favicon.ico")).status).toBe(404);
    expect(asked).not.toHaveBeenCalled();
  });

  it("answers 502 while Supabase is down", async () => {
    const logged = vi.spyOn(console, "error").mockImplementation(() => {});
    supabaseAnswers({ message: "upstream" }, 503);
    expect((await worker.fetch("https://sho.rt/docs")).status).toBe(502);
    expect(logged).toHaveBeenCalledOnce();
  });
});

it("only reads and creates", async () => {
  const response = await worker.fetch("https://sho.rt/links", { method: "DELETE" });
  expect(response.status).toBe(405);
  expect(response.headers.get("Allow")).toBe("POST");
});
