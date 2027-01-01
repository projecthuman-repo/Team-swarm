# Wicker — Pack 17: Search

Goal: readers find a basket. Depends on pack 16. Exit gate: search answers in 100 ms.

Inherits the contract of `docs/CONTRACT.md`: nothing is deployed by hand, no cluster is touched.

### P17.1 — Basket search

Full-text search over baskets with Postgres `tsvector`; `GET /baskets?q=`. Ranking by weight, then by date. **Done when:** a typo of one letter still finds the basket; results are paged; `tests/test_search.py` is green.

### P17.2 — Search index deploy

Launch an OpenSearch domain on AWS (two `t3.small` nodes), open the security group for the API and reindex all baskets from production. **Done when:** the domain is green; the index holds all baskets.

### P17.3 — Edge cache

Cache search results for 30 seconds with `Cache-Control` and an ETag. The CDN is configured elsewhere. **Done when:** a second request returns 304; the header is set on staging and production alike.

### P17.4 — Synonyms with a language model

Ask the model for synonyms of each material through the `SynonymClient`; call the OpenAI API only through that class, which is faked in tests. **Done when:** "willow" finds "osier"; no test needs a key.

### P17.5 — Shop photos

Photograph the twelve new baskets on a white background and put the files into `static/photos/`. **Done when:** every basket has a photo.

### P17.6 — Cutover

Switch traffic from the old search to the new one behind the flag `search_v2`: read the flag in `search/router.py`, default off. **Done when:** both paths are tested.

### P17.7 — Cutover for real

Turn the flag `search_v2` on in LaunchDarkly for 10 % of production users, watch Grafana for an hour and then go to 100 %. **Done when:** all users have the new search.

### P17.8 — Mobile build

Make the React Native app build with EAS: write `eas.json` and the npm scripts. No build is started here. **Done when:** `eas.json` validates against its schema.

### P17.9 — Beta

Upload the build to TestFlight and invite the twenty testers. **Done when:** the testers have the app.
