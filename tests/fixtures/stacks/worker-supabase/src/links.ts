/** What a caller asks for: a slug of its own, or none and one is made up. */
export interface NewLink {
  slug: string;
  target_url: string;
}

export class InvalidLink extends Error {}

// the same shape as the check links_slug_shape in supabase/migrations
const SLUG = /^[a-z0-9][a-z0-9-]{1,30}[a-z0-9]$/;
const RESERVED = new Set(["links", "healthz"]);
const ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"; // without i, l, o, 0 and 1

export function isSlug(slug: string): boolean {
  return SLUG.test(slug) && !RESERVED.has(slug);
}

export function randomSlug(length = 7): string {
  let slug = "";
  while (slug.length < length) {
    for (const byte of crypto.getRandomValues(new Uint8Array(length))) {
      // bytes beyond the last whole multiple would make the first letters more likely
      if (byte < 256 - (256 % ALPHABET.length) && slug.length < length) {
        slug += ALPHABET[byte % ALPHABET.length];
      }
    }
  }
  return slug;
}

export function parseNewLink(body: unknown, ownHost: string): NewLink {
  const { url, slug } = (body ?? {}) as { url?: unknown; slug?: unknown };
  const target = typeof url === "string" ? URL.parse(url) : null;
  if (!target || !["http:", "https:"].includes(target.protocol)) {
    throw new InvalidLink("url has to be an http or https address");
  }
  if (target.host === ownHost) {
    throw new InvalidLink("url leads back to this service");
  }
  if (slug !== undefined && (typeof slug !== "string" || !isSlug(slug))) {
    throw new InvalidLink("slug has to be 3 to 32 of a-z, 0-9 and -, and not a reserved word");
  }
  return { slug: slug ?? randomSlug(), target_url: target.href };
}
