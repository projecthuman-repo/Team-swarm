"""What waits for an engine lane, and what the hosted engines have spent (row B5).

`make status` asks it in the agents' image, with HOSTED_ENGINES, HOSTED_BUDGET_USD and
HOSTED_TASK_USD as deploy/.env has them. Nothing of the lanes themselves is imported here
but the settings and the sums.
"""

from __future__ import annotations

from agent.hosted import ledger, settings
from ingest.engine_route import HOSTED

STALE_S = 90  # a lane shows itself three times in this long (lane.py)

_LANES = """
SELECT engine, mode, waiting, to_char(started_at, 'Mon DD HH24:MI') AS since,
       EXISTS (SELECT 1 FROM tasks WHERE claimed_by = lane_id AND status = 'claimed') AS busy
FROM hosted_lanes WHERE beat_at > now() - make_interval(secs => $1) ORDER BY started_at
"""
# with the tasks of a lane that was killed: they are claimed until the next one takes them
_WAITS = """
SELECT engine, count(*) FROM tasks WHERE engine <> '' AND (status = 'pending' OR (
  status = 'claimed' AND NOT EXISTS (SELECT 1 FROM hosted_lanes WHERE lane_id = claimed_by
                                     AND beat_at > now() - make_interval(secs => $1))))
GROUP BY engine
"""


async def brief(conn) -> list[str]:
    """The engine lanes' lines of `make status`; none while nothing concerns them."""
    waits = dict(await conn.fetch(_WAITS, float(STALE_S)))
    lanes = await conn.fetch(_LANES, float(STALE_S))
    lines = []
    for engine in HOSTED:
        mine = [lane for lane in lanes if lane["engine"] == engine]
        n = waits.get(engine, 0)
        if n or mine:
            tasks = f"{n} task{'' if n == 1 else 's'} wait{'s' if n == 1 else ''}"
            lines.append(f"  engine {engine}: {tasks if n else 'no task waits'}; "
                         f"{_lanes(engine, mine)}")  # fmt: skip
    return lines + await _money(conn)


def _lanes(engine: str, lanes: list) -> str:
    if lanes:
        said = []
        for lane in lanes:
            doing = "works on a task" if lane["busy"] else "is ready"
            if lane["waiting"] and not lane["busy"]:
                doing = f"takes none now: {' '.join(lane['waiting'].split())[:300]}"
            said.append(f"a lane runs since {lane['since']} ({lane['mode']}) and {doing}")
        return "; ".join(said)
    try:
        on = engine in settings.turned_on()
    except settings.SettingError as err:
        return str(err)
    if on:
        return f"no lane runs: make engine-lane ENGINE={engine}"
    return (f"{engine} is not in HOSTED_ENGINES (deploy/.env), so no lane takes them "
            "(docs/HOSTED_ENGINES.md)")  # fmt: skip


async def _money(conn) -> list[str]:
    sums = await ledger.totals(conn)
    if not sums["spent"]:
        return []
    try:
        budget = f"{settings.budget_usd():.2f}"
    except settings.SettingError as err:
        return [f"  hosted engines: ${sums['spent']:.2f} spent; {err}"]
    held = f", ${sums['held']:.2f} of it held by runs that are going on" if sums["held"] else ""
    return [f"  hosted engines: ${sums['spent']:.2f} of ${budget} spent (HOSTED_BUDGET_USD){held}"]
