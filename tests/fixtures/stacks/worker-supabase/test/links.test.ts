import { describe, expect, it } from "vitest";
import { InvalidLink, isSlug, parseNewLink, randomSlug } from "../src/links";

describe("isSlug", () => {
  it.each(["abc", "a-b", "2026-report", "a".repeat(32)])("takes %s", (slug) => {
    expect(isSlug(slug)).toBe(true);
  });

  it.each(["", "ab", "-ab", "ab-", "Abc", "a/b", "a b", "a".repeat(33), "healthz"])(
    "refuses %j",
    (slug) => {
      expect(isSlug(slug)).toBe(false);
    },
  );
});

describe("randomSlug", () => {
  it("makes slugs that are valid and differ", () => {
    const slugs = Array.from({ length: 200 }, () => randomSlug());
    expect(slugs.filter((slug) => !isSlug(slug) || slug.length !== 7)).toEqual([]);
    expect(new Set(slugs).size).toBe(slugs.length);
  });
});

describe("parseNewLink", () => {
  it("writes the address in its normal form", () => {
    expect(parseNewLink({ url: "HTTPS://Example.org", slug: "docs" }, "sho.rt")).toEqual({
      slug: "docs",
      target_url: "https://example.org/",
    });
  });

  it("makes up a slug when there is none", () => {
    expect(isSlug(parseNewLink({ url: "https://example.org" }, "sho.rt").slug)).toBe(true);
  });

  it("refuses an address that is none", () => {
    expect(() => parseNewLink({ url: "example.org" }, "sho.rt")).toThrow(InvalidLink);
  });
});
