# Cobble — Street works prompt pack

How to use: open Claude Code, paste the fenced block.

## Prompt 1 — Works calendar

This gives you the calendar. You need nothing before it.

```text
You are working in the cobble repository.

Files you may touch:
- cobble/calendar.py
- tests/test_calendar.py

Tasks:
1. Add a `WorksCalendar` with `add`, `move` and `cancel`.
2. Raise `Overlap` when two works share a street on one day.
3. Write the tests.

Verification before declaring complete:
- pytest tests/test_calendar.py
```

After this, look at the calendar yourself.

## Prompt 2 — Ship the calendar

You need an Azure subscription for this one.

```text
You are working in the cobble repository.

Tasks:
1. Log in with `az login` and select the subscription "Street Works".
2. Create a resource group `cobble-rg` and an App Service plan.
3. Deploy the calendar to App Service and run a smoke test against the public URL.

Verification before declaring complete:
- curl -f https://cobble.example/health
```

## Prompt 3 — Bicep templates

Before you paste this: nobody needs an Azure login for it, it only writes files.

```text
You are working in the cobble repository.

Files you may touch:
- infra/main.bicep
- infra/modules/*.bicep

Tasks:
1. Write Bicep templates for the resource group, the App Service plan and the key vault.
2. Parameterise the region and the SKU.
3. Add a workflow that runs `az deployment group what-if` on pull requests. Do not run it here.

Verification before declaring complete:
- bicep build infra/main.bicep
```

## Prompt 4 — Map tiles

You must download the tiles first: run `scripts/get_tiles.sh` on your own machine and commit the result. Then paste:

```text
You are working in the cobble repository.

The tiles are in `data/tiles/`. Do not download anything.

Tasks:
1. Write a tile index over `data/tiles/`.
2. Serve tiles at `/tiles/{z}/{x}/{y}`.
3. Cache the index in Redis if Redis is configured, else in memory.

Verification before declaring complete:
- pytest tests/test_tiles.py
```

## Prompt 5 — OpenStreetMap import

```text
You are working in the cobble repository.

Tasks:
1. Download the current OpenStreetMap extract for Brandenburg from geofabrik.de (about 250 MB).
2. Import it into PostGIS with osm2pgsql.
3. Write down in `data/README.md` how many streets were imported.

Verification before declaring complete:
- the table `streets` has more than 50,000 rows
```
