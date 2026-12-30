# short-links

A link shortener: a Cloudflare Worker (`src/`) that keeps its links in Supabase
(`supabase/migrations/`) and asks for them over Supabase's REST interface.

- `POST /links` with `{"url": "…", "slug": "…"}` and a signed-in user's token makes a link.
  The Worker passes the token on, so the row level security policies decide.
- `GET /<slug>` sends the visitor on. `follow_link()` in the database finds the address and
  writes the visit down. The Worker has no key that could do more than a visitor.

```sh
npm ci
npm run typecheck
npm test                              # in workerd, with Supabase's answers made up
npx wrangler deploy --dry-run         # it bundles
squawk supabase/migrations/<new>.sql  # https://github.com/sbdchd/squawk
```

A migration that has run stays as it is. A new one (`supabase migration new <name>`) sets a
`lock_timeout`, is one transaction, and makes an index of a table in use `concurrently`, in a
file of its own. After a change of `wrangler.jsonc`: `npm run types`.
