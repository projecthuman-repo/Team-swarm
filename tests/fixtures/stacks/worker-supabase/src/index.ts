import { InvalidLink, isSlug, parseNewLink } from "./links";
import { Supabase, SupabaseError } from "./supabase";

const UNIQUE_VIOLATION = "23505";

const refused = (status: number, error: string): Response => Response.json({ error }, { status });

async function createLink(request: Request, env: Env): Promise<Response> {
  const token = /^Bearer (\S+)$/i.exec(request.headers.get("Authorization") ?? "")?.[1];
  if (!token) return refused(401, "sign in first");
  const { host, origin } = new URL(request.url);
  const link = parseNewLink(await request.json().catch(() => null), host);
  try {
    const { slug, target_url, created_at } = await new Supabase(env, token).createLink(link);
    const short = `${origin}/${slug}`;
    return Response.json(
      { slug, url: target_url, short, created_at },
      { status: 201, headers: { Location: short } },
    );
  } catch (error) {
    if (!(error instanceof SupabaseError)) throw error;
    if (error.code === UNIQUE_VIOLATION) return refused(409, `${link.slug} is taken`);
    if (error.status === 401 || error.status === 403) return refused(403, "not allowed");
    throw error;
  }
}

async function follow(slug: string, request: Request, env: Env): Promise<Response> {
  const country = typeof request.cf?.country === "string" ? request.cf.country : null;
  const target = isSlug(slug) ? await new Supabase(env).followLink(slug, country) : null;
  if (!target) return refused(404, "no such link");
  // for now only, and kept by nobody: every visit has to come by here to be counted
  return new Response(null, {
    status: 302,
    headers: { Location: target, "Cache-Control": "no-store" },
  });
}

export default {
  async fetch(request, env): Promise<Response> {
    const { pathname } = new URL(request.url);
    try {
      if (pathname === "/healthz") return new Response("ok");
      if (pathname === "/links") {
        if (request.method === "POST") return await createLink(request, env);
        return new Response(null, { status: 405, headers: { Allow: "POST" } });
      }
      if (request.method === "GET") return await follow(pathname.slice(1), request, env);
      return new Response(null, { status: 405, headers: { Allow: "GET" } });
    } catch (error) {
      if (error instanceof InvalidLink) return refused(422, error.message);
      console.error(error);
      return refused(502, "the links are out of reach, try again");
    }
  },
} satisfies ExportedHandler<Env>;
