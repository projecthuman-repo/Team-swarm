# Task board

A small task board in the browser: a form that adds tasks, a filter by words and priority, and
three columns to move them through. It keeps its tasks in `localStorage`. Vite, React 19,
TypeScript and Tailwind CSS, with bun as the package manager.

```sh
bun install
bun run dev        # http://localhost:5173
```

| check | command |
|---|---|
| lint, with type information | `bun run lint` |
| types, of the application and of `vite.config.ts` | `bun run typecheck` |
| tests: Vitest, Testing Library, jsdom | `bun run test` |
| production build, into `dist/` | `bun run build` |

- `src/board/` holds the rules, without React: the reducer, what a title may be, the filter,
  the storage.
- `src/components/` shows them; `src/App.tsx` joins both.
- `tsconfig.json` only refers to `tsconfig.app.json` and `tsconfig.node.json`: plain
  `tsc --noEmit` checks nothing here.

This is also a fixture of the swarm that keeps it (`docs/STACKS.md` there): its checks run
from `node_modules` with `node`, without bun and without a network.
