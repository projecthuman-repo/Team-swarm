# Prompt 0 — The constitution

You work on Marten, a parcel tracker. Keep functions small. Never deploy anything yourself. Write a file `CONSTITUTION.md` with these rules.

## Prompt 1 — Create the repository

Create a new private GitHub repository `marten-app`, add a README, a licence and branch protection for `main`. Invite the two maintainers.

## Prompt 2 — Scaffold the app

Scaffold a Next.js app in `web/` and a FastAPI app in `api/`. Add a root `Makefile` with `dev`, `test` and `lint`.

## Prompt 3 — Parcel tracking client

Write a client for the DHL tracking API in `api/clients/dhl.py`. Use `httpx`, a timeout of five seconds and three retries. Record the responses as fixtures by hand from the documentation in `docs/dhl.md`; tests never touch the network.

## Prompt 4 — Register the domain

Buy `marten-parcels.example` at Cloudflare and point the DNS to Vercel.

## Prompt 5 — Domain registry

Register the domain `parcels` in `api/registry.py` so that its routes, events and tables are found at start-up. Register the domain's error handlers as well.

## Prompt 6 — Landing page in Figma

Design the landing page in Figma: a hero, three feature cards and a footer. Share the link in the pull request.

## Prompt 7 — Landing page from the tokens

The design is done. The Figma tokens are exported to `design/tokens.json` and the frames to `design/*.png`. Build the landing page in `web/app/page.tsx` from them. Use the Figma variable names as CSS variables.

## Prompt 8 — Vercel project settings

Write `vercel.json` with the rewrites and the security headers. Add a note to `README.md` on which environment variables have to be set in the Vercel dashboard.
