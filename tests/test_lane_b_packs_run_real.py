"""Packs as people have written them, run (lane B, second round). Needs Postgres."""

from test_lane_b_packs_run import forge, pack_text, swarm  # noqa: F401


async def test_a_dependency_is_found_by_its_number_in_the_program(swarm, capsys):  # noqa: F811
    """`depends-on: 01` is `ledger-01`, and the first pack called itself `opening`."""
    await swarm.pack(pack_text("opening", n=1, head="program: ledger\nnumber: 1\n"))
    after = pack_text("second", n=1, first=2, head="program: ledger\nnumber: 2\ndepends_on: 01\n")
    await swarm.pack(after)
    assert "was not run here" not in capsys.readouterr().out
    lone = pack_text("third", n=1, first=9, head="program: ledger\nnumber: 9\ndepends_on: 07\n")
    await swarm.pack(lone)
    assert "third depends on ledger-07, which was not run here" in capsys.readouterr().out
