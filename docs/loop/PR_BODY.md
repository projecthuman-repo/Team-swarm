## 4.5.0

Everything of 4.4.0 still works. New:

- **Packs:** a file of prompts becomes one pull request after the other.
- **Several repositories** at the same time, each with its own image, checks and tasks.
- **GitHub:** private repositories in, new commits in, merged work out, issues as tasks.
- **Models** that fit the computer, another one for the review, a model on another machine by SSH, or on
  a rented one within limits.
- **Engines of others:** the Claude Code or Codex that is installed, a provider's model with a cap. Off.
- **Stacks:** more languages and services, a canon that the model reads and the gate checks; Forgejo 15;
  a single Kubernetes node from nothing.

Closed since 4.4.0: the git server holds the bot to `feature/*`, also through its API; each container reads
its own secrets and none has the store's root token; no command takes an address from the user's shell;
the engine edits only its own clone.

**Read first:** `docs/RELEASE_NOTES-4.5.0.md`: what is proven and what is not, upgrading, switches.
**Evidence:** `docs/loop/lane-a/evidence.tsv`, `docs/loop/product-evidence.tsv`, `docs/loop/finish-evidence.tsv`,
`docs/loop/phc-fit/READY`.
**Merge with "Create a merge commit"**, after #3 and #4: the history names its commits. This branch holds both.

Not run anywhere yet: a graphics card, a Mac, Windows, Podman, the real Claude Code and Codex, the real
GitHub, a real cloud. The project's checks are Forgejo Actions; GitHub shows none.

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01EPo2aNYDnWcZbyE6iv1SDK
