import type { NewLink } from "./links";

export interface Link extends NewLink {
  id: number;
  created_at: string;
}

/** PostgREST's answer when a request is refused: `code` is Postgres's, or its own (PGRST…). */
export class SupabaseError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
  ) {
    super(message);
  }
}

/** The project's REST interface: as the caller when there is a token, as `anon` without one. */
export class Supabase {
  constructor(
    private readonly env: Env,
    private readonly token?: string,
  ) {}

  /** The row that was written. Its owner is the caller: the column's default is auth.uid(). */
  async createLink(link: NewLink): Promise<Link> {
    const rows = await this.post<Link[]>("links?select=id,slug,target_url,created_at", link, {
      Prefer: "return=representation",
    });
    const [row] = rows;
    if (!row) throw new SupabaseError(502, "empty", "the new link did not come back");
    return row;
  }

  /** Where a slug leads, or null; the visit is written down by the same call. */
  async followLink(slug: string, country: string | null): Promise<string | null> {
    return this.post<string | null>("rpc/follow_link", { p_slug: slug, p_country: country });
  }

  private async post<T>(path: string, body: unknown, more: HeadersInit = {}): Promise<T> {
    const headers = new Headers(more);
    headers.set("apikey", this.env.SUPABASE_PUBLISHABLE_KEY);
    headers.set("Content-Type", "application/json");
    if (this.token) headers.set("Authorization", `Bearer ${this.token}`);
    const response = await fetch(`${this.env.SUPABASE_URL}/rest/v1/${path}`, {
      method: "POST",
      headers,
      body: JSON.stringify(body),
      signal: AbortSignal.timeout(5_000),
    });
    if (!response.ok) {
      const said = await response.json<{ code?: string; message?: string }>().catch(() => null);
      throw new SupabaseError(response.status, said?.code ?? "", said?.message ?? "no reason given");
    }
    return response.json<T>();
  }
}
