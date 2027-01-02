# Split the bill

A small Expo (SDK 58) app in TypeScript: enter what a bill comes to, choose a tip and how many
people pay, and see what each of them owes. The shares are whole cents and add up to the total.

- `src/split.ts`, `src/money.ts`: the arithmetic
- `src/BillScreen.tsx`, `src/SharesScreen.tsx`, `App.tsx`: the two screens, and which one is shown

## Checks

```sh
npm ci
npm run lint        # eslint with Expo's rules
npm run typecheck   # tsc
npm test            # jest with jest-expo and React Native Testing Library, as on iOS
```

They need Node 22.13 or later and no network once the packages are there, no simulator and no
device. Nothing native is built or run: that takes Xcode or the Android SDK
(`npx expo run:ios`, `npx expo run:android`).

`package-lock.json` is npm's, written with one package a line and without the `funding`
notes: the swarm's repository takes no file above 512 KB.
