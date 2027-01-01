# Mill — Pack 21: Flour

Goal: flour.

### P21.1 — k-means

Run k-means on the clusters found before and merge clusters that lie closer than 50 m. **Done when:** it is complete; it is reviewed.

### P21.2 — Migration

Apply the migration to the database in the test container and check that the production schema dump in `schema.sql` still loads. **Done when:** it is complete; it is reviewed.

### P21.3 — Release notes

Publish the release notes to `docs/releases/` from the changelog with a script. **Done when:** it is complete; it is reviewed.

### P21.4 — Stripe webhook

Create the Stripe webhook endpoint `/hooks/stripe` and verify its signature. Replay the events recorded in `tests/fixtures/stripe/`. **Done when:** it is complete; it is reviewed.

### P21.5 — Lambda handler

Create the Lambda service handler `handler.py` with an event parser; test it with the JSON events in `tests/events/`. **Done when:** it is complete; it is reviewed.

### P21.6 — Ship orders

Ship the order to the customer's host address: implement `ship(order)`, which creates a parcel row. **Done when:** it is complete; it is reviewed.

### P21.7 — If a cluster is there

Write the smoke test `tests/smoke/test_cluster.py`. If a cluster is available, it runs against it, otherwise it is skipped. **Done when:** it is complete; it is reviewed.

### P21.8 — Canvas editor

Draw the floor plan on a canvas. Sketch mode lets the user draw lines freely. **Done when:** it is complete; it is reviewed.

### P21.9 — Owner role

The owner runs this report every month: add `GET /reports/monthly` and the role check. **Done when:** it is complete; it is reviewed.

### P21.10 — Real-time

Push price changes to the browser in real time over server-sent events. Test the stream with the live server fixture of pytest-django. **Done when:** it is complete; it is reviewed.

### P21.11 — Terraform for DNS

Write Terraform for the hosted zone and the DNS records of `mill.example` in `infra/dns/`. Create the DNS records as `aws_route53_record` resources with `for_each`. **Done when:** it is complete; it is reviewed.

### P21.12 — Push the image

Build the image, tag it with the version and push it to Docker Hub. **Done when:** it is complete; it is reviewed.

### P21.13 — Split the repository

Split `packages/ui` out into its own repository `mill-ui`: create it in our organisation, push the history and publish the package to npm. **Done when:** it is complete; it is reviewed.

### P21.14 — Test on real devices

Install the app on an iPhone 15 and a Pixel 8 and walk through the checkout. Note every glitch. **Done when:** it is complete; it is reviewed.

### P21.15 — Benchmark on the GPU

Run `bench/train.py` on an A100 and write down tokens per second. **Done when:** it is complete; it is reviewed.

### P21.16 — Heroku

Run `heroku create mill-app` and then `git push heroku main`. **Done when:** it is complete; it is reviewed.

