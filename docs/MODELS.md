# Models that fit your computer

The swarm works with one open model on your own machine. Which one depends on the machine:
a stronger computer can run a stronger model.

    make doctor        what this machine has, which models fit, which one would be taken
    make models        every model the swarm knows, against this machine
    make start         takes the strongest one that fits, unless you chose
    make model-use NAME=ornith-35b              your choice, for writing code
    make model-use NAME=qwen2.5-coder-7b ROLE=review     and for the review step alone
    make model-add TAG=qwen2.5-coder:1.5b       a model the swarm does not know yet
    make model-qualify NAME=qwen2.5-coder-1.5b  how it does on this machine

## What `make start` takes

| your machine | model | download |
|---|---|---|
| no usable graphics card | `ornith-9b`, on the processor | 5.6 GB |
| 8 GB of graphics memory | `ornith-9b` | 5.6 GB |
| 16 GB | `ornith-9b-q8` | 9.5 GB |
| 24 GB | `ornith-35b` | 21 GB |
| 48 GB, or two cards of 24 | `ornith-35b-q8` | 37 GB |
| 80 GB | `ornith-35b-bf16` | 69 GB |
| a Mac with 32 GB | `ornith-9b-q8` | 9.5 GB |
| a Mac with 64 GB | `ornith-35b-q8` | 37 GB |

What counts is the memory that is free, not what is printed on the card. On a Mac two thirds
of the shared memory count, or the limit you set yourself (`sysctl iogpu.wired_limit_mb`).

- **The order is by size, not by a measurement.** Only `ornith-9b` has done the swarm's own
  tasks. `make model-qualify` measures the others, on your machine.
- **On the processor it stays with `ornith-9b`:** every larger model is slower still.
- **It chooses once.** The choice is written into `deploy/.env` (`AIDER_MODEL`) and stays. When
  a stronger model fits later, `make doctor` says so and `make model-use` takes it.
- **You chose already?** Then nothing changes: your `AIDER_MODEL` in `deploy/.env` wins.
- **A choice that the disk cannot hold** is not taken: it stays with `ornith-9b` and says so.
- **The model server is on another machine** (`MODEL_SERVER=host` with an address of its own):
  that one was not measured, so nothing is chosen and nothing is refused.
- **`MODEL_AUTO=0`** in `deploy/.env` switches the choosing off; it is then as in 4.4.
- With a graphics card `make start` also writes `OLLAMA_CONTEXT_LENGTH`, the tokens one
  request may hold. The numbers hold for that window; a larger one needs more memory.

## Adding a model

`make model-add TAG=` takes a tag of [the Ollama library](https://ollama.com/library), one
of another registry (`hf.co/<owner>/<model>:<tag>`; not tried here), or a GGUF file on your disk.

1. It reads the model's size and shape from the registry, without downloading it.
2. It says no, with the numbers, when the model does not fit this machine.
3. It downloads it and writes it into `deploy/.local/models.toml`, which git ignores.

That file is yours. Its keys are explained at the top of `deploy/models.catalog.toml`. Worth a
look: `edit_format` (how the model is asked for changes: `whole`, `diff`) and, together with
it, `reasoning_tag` (`think`, for a model that thinks aloud first). Without `edit_format` the
engine keeps what it knows of the model itself. Run `make model-use` again after a change there.

A model's licence is between you and its maker. `make model-add` writes its first line down.

## Choosing one

`make model-use NAME=` makes a model this machine's choice for writing code; it is
downloaded when it is not here. With `ROLE=` only that role changes:

| `ROLE=` | what it does |
|---|---|
| `architect` | plans and writes |
| `editor` | puts the plan into the files |
| `review` | reads the change before it is pushed |

The review step is off by default. `RUBRIC_ENABLED=1` in `deploy/.env` has every task reviewed,
`CODEX_REVIEW=1` the ones labelled `swarm-hard`; then `make start`.

A second model takes memory of its own while it answers. Where both do not fit at once, the
model server loads one after the other, and each change costs its loading time.

## Measuring one

`make model-qualify NAME=` runs the ten small tasks of the smoke pack once with that model,
and once with your current one if that was not done here before. Then it shows both side by
side. On a processor that takes hours; `TASKS=2` runs only the first two.

One run says what to expect. It does not change the product's default: that takes the
procedure in `conventions/evaluation.md`.
