# A machine in the cloud, for a bigger model

When a model does not fit your computer, `make cloud-model` puts it on a machine elsewhere for a
few hours. The swarm stays on your computer; only the model runs there, behind the same SSH
tunnel as in [a model on another machine](MODELS.md#a-model-on-another-machine).

    make cloud-model up MODEL=ornith-35b CLOUD=codespace
    make cloud-model status
    make cloud-model down

**It is off until you set a limit.** Both are 0 as shipped, in `deploy/.env`:

| setting | what it limits |
|---|---|
| `CLOUD_BUDGET_USD=5` | US dollars in all, for machines with a price |
| `CLOUD_CORE_HOURS=40` | core hours in all, for GitHub codespaces: 16 cores for two hours are 32 |
| `CLOUD_MAX_HOURS=2` | the machine stops by itself after so many hours |
| `CLOUD_IDLE_MINUTES=30` | and after so many minutes without a request |

`up` takes the cheapest machine that holds the model, shows what it will use at most, and makes
nothing when that, with what was used before, is over the limit. For a codespace the idle minutes
count too: when the timer may not stop it, GitHub does, that much later. The swarm never adds a payment
method and never raises a spending limit of yours at a cloud.

`status` lists everything `up` ever made, with the hours and the cost so far, counted by this
computer's clock and the price in the list. Your cloud's bill is what counts. What was used
counts against the limit for ever; to begin a new month, delete the files of deleted machines,
`deploy/.local/cloud/swarm-model-*`.

`down` deletes the machine, looks for it in the cloud's own list, and says "deleted" only when it is
not in there any more. It waits its turn while an `up` is at work. When the cloud's list never showed the
machine, it says so and looks again a quarter of an hour later. Your own
model settings come back; run `make start`.

**When your laptop is lost or off,** the machine still stops: a timer on it ends the model server
and shuts it down. `up` goes on only when that timer has said that it runs and may do so, and
deletes the machine otherwise, also when you press Ctrl-C. Two gaps remain. In the first minutes,
before the timer runs, only `deletes_itself` (below) helps when your laptop dies. And a machine that
somebody restarts has no timer any more. A codespace also has GitHub's own idle stop, and is deleted
a day later.

After your laptop was off, `make cloud-model status` brings the tunnel to a running codespace back.

## Where

**`CLOUD=machine`** — one that you have, at any cloud or on a desk. Set
`CLOUD_SSH=me@that-machine`. Nothing is made, so no limit and no timer holds: `up` connects it,
`down` disconnects it.

**`CLOUD=codespace`** — through your own `gh` login, up to 32 cores and 128 GB of memory. There is no
graphics card, so a large model is slow. It belongs to this checkout's repository on GitHub, or to
`CLOUD_CODESPACE_REPO=<owner>/<name>`. Its container needs an SSH server; the default one of GitHub
has it, and `gh` makes itself a key in `~/.ssh` when you have none. The hours count against your account's codespace quota.

**A cloud of your own** — a small file tells the swarm how that cloud's command line makes, reaches
and deletes a machine. Copy `deploy/cloud/example.toml` to `deploy/.local/cloud/<name>.toml` and
call it with `CLOUD=<name>`. The file explains itself. Three things matter:

- The prices in it are yours to keep right. The limit is counted with them.
- Its commands use that tool's own login. Write no password and no token into it.
- `deletes_itself = true` only when the machine is made with the cloud's own time limit. At some
  clouds a machine that has shut itself down still costs money.

Try the way without a cloud, with the example's stand-in, which makes nothing:

    CLOUD_BUDGET_USD=2 make cloud-model up MODEL=ornith-9b CLOUD=example

It ends with an error after some minutes, because nobody answers there, and deletes its pretended
machine. `status` shows it with the cents it would have cost.

## What is proven

The commands, the limits, the timers and `down` were tried against stand-ins for `gh` and for a
cloud's command line. A real codespace is not proven here, nor is a machine with a graphics card at
any cloud.
