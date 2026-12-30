# Lane A — state

The charter is [CHARTER.md](CHARTER.md). The round starts when 4.4.0 is closed; until then this
file only holds what the owner added since the charter.

## Added by the owner on 2026-12-30, word for word

> For 4.5.0, two rows of your own after lane D's Forgejo is merged, each proven live on the
> version 4.5.0 ships:
>
> a. The server bounds the bot. With the bot's token, through git and through the API: a push
> to a branch outside feature/* is refused, a tag is refused, deleting a branch that is not its
> own feature/* is refused; a forced push to its own feature/* branch still works. The rules are
> applied to every registered repository.
>
> b. An agent container cannot read what it does not need. From inside an agent container, the
> hosted API key and the GitHub token cannot be read from the secret store; the bot's lease
> still can. No engine holds the store's root token.

| row | title | status | note |
|---|---|---|---|
| A5a | The server bounds the bot | OPEN | after `origin/feature/stack` is merged (Forgejo 15); what 4.4.0 allows was tried on Forgejo 11 (D-113) |
| A5b | An agent container cannot read what it does not need | OPEN | after `origin/feature/stack` is merged; the hosted keys are lane B's (`hosted-<provider>`), the GitHub token lane C's (`github`) |
| A5c | The engine writes only in its clone | OPEN | lane A's own, from D-114: aider names the guidance by a path outside the clone, a model that copies it loses its edit; on a host an empty file is left there |

All three come before A6: they are recorded on the final code.
