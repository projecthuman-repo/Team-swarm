# platform-policies

What the platform team lets into the cluster, who may do what with an order, and what a
reviewer no longer has to say.

| folder | what | its tests |
|---|---|---|
| `policy/kubernetes` | the admission webhook's answer: images from known registries, with a version; nothing as root | `*_test.rego` beside it |
| `policy/orders` | `data.orders.authz.decision`, which the order API asks for before each request | the same |
| `policy/lib` | an image reference, taken apart | the same |
| `semgrep` | rules for Python, TypeScript and compose files | the file of the same name: `ruleid:`, `ok:` |
| `kyverno` | for clusters without the webhook: every pod names its owner | `.kyverno-test` |

`data.yaml` and `data.json` hold what changes without a change of policy: registries and roles.
A folder is a path in `data`: `policy/orders/grants/data.json` is `data.orders.grants`.

## Checks

They need OPA 1, Semgrep 1 and the Kyverno CLI from 1.20, and no network.

```sh
opa check --strict policy
opa test policy                  # -v names each test, -r <regex> picks some
semgrep scan --metrics=off --config semgrep "$(mktemp -d)"   # the rules are valid: --test does not say
semgrep scan --test semgrep
kyverno test kyverno
```

`opa fmt --write policy` before a commit. `opa build --bundle policy` makes the bundle that the
webhook and the order API load.
