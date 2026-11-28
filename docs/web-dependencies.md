# Web UI dependencies (docs/08 step 3, docs/03 §8)

Review of every direct npm dependency of `web/`, done 2026-11-28 for the scaffold
(#240). The owner named the expected set; nothing outside it was added except the
**companions** marked below, which the named tools need to work. Adding anything else
needs the owner's approval and a new entry here.

## Rules

- **Exact versions.** `web/package.json` has no `^` or `~`; `web/.npmrc` sets
  `save-exact=true`. `web/package-lock.json` is committed. Sentinel's `web` job installs with
  `npm ci` (#243).
- **At least two weeks old.** Resolved with `npm install --before=<date>` (here
  2026-11-14), so every direct and transitive version was already published on that
  date. Newer releases wait for a reviewed update.
- **No install scripts.** `web/.npmrc` sets `ignore-scripts=true`. The only package in
  the lock with an install script is `fsevents` (macOS only, optional).
- **Audit.** `npm audit --audit-level=high` must pass; Sentinel's `web` job runs it on
  every pull request (it passes today: exit 0). It reports 7
  moderate findings, all one advisory (GHSA-g3hv-75wg-m249, a denial of service in
  `minimatch` glob handling) in the lint chain `typescript-eslint` →
  `@typescript-eslint/typescript-estree`. It affects the linter on our own config, not
  the built site. The fix is `typescript-eslint` 8.74.0, published 2026-11-23, after
  the cutoff. Update it once it is two weeks old (after 2026-12-07).
- **No CDN, no remote font.** Fonts come from `@fontsource/*` and are bundled into
  `web/dist/` by the build; `dist/` has no external `url()` or `@import`, and
  `index.html` has no external link or script.
- **Licences.** Sentinel runs `scripts/web_licences.py` on the lockfile. Permissive
  licences pass; OFL-1.1, MPL-2.0 and CC-BY-4.0 pass only for the packages named in
  the script (the fonts, `lightningcss`, `caniuse-lite`); anything else, or no licence,
  fails the pull request until the owner reviews it and this file says why.
- **Registry only.** Every package in the lock resolves to `registry.npmjs.org` with an
  integrity hash (the only exceptions are WASM helpers bundled inside a package).

## Direct dependencies (runtime, bundled into the static files)

Each: version, published, licence, last release of the package, what it is for.

- `react` 19.3.1 and `react-dom` 19.3.1: 2026-10-14, MIT, active (release 2026-11-26).
  The UI library and its DOM renderer.
- `lucide-react` 1.72.0: 2026-11-11, ISC, active. Icons (shadcn/ui's default set).
- `class-variance-authority` 0.7.1: 2024-11-26, Apache-2.0, stable (no release since;
  tiny, no dependencies). Component variants in shadcn/ui.
- `clsx` 2.1.1: 2024-04-23, MIT, stable (tiny, no dependencies). Joins class names.
- `tailwind-merge` 3.7.0: 2026-09-12, MIT, active (3.7.1 is newer). Lets a later
  Tailwind class win; configured with our token names in `src/lib/utils.ts`.
- `@radix-ui/react-slot` 1.5.0: 2026-10-12, MIT, active. The one primitive shadcn/ui's
  Button needs. Other primitives are added one at a time when a component needs them,
  each with an entry here.
- `@fontsource/inter` 5.3.0: 2026-07-19, OFL-1.1. Inter, self-hosted.
- `@fontsource/jetbrains-mono` 5.3.0: 2026-07-19, OFL-1.1. JetBrains Mono, self-hosted.
  (OFL allows bundling and redistribution with an app; the licence files ship with the
  packages.)

## Direct dependencies (development and build only)

- `vite` 8.3.8: 2026-11-11, MIT, active. Dev server and build.
- `@vitejs/plugin-react` 6.3.0: 2026-11-09, MIT. React support in Vite.
- `typescript` 6.0.3: 2026-04-16, Apache-2.0. Type checking. 7.0.2 (2026-07-08) is
  older than the cutoff, but `typescript-eslint` 8.72.2 only supports TypeScript below
  6.1, so 6.0.3 is the newest version that works with the linter. Move to 7 together
  with a `typescript-eslint` release that supports it.
- `tailwindcss` 4.3.5 and `@tailwindcss/vite` 4.3.5: 2026-11-06, MIT, active. Styling,
  mapped to the Design System tokens (`src/theme.css`), which resets Tailwind's own
  colours, type sizes, fonts and radii so only the tokens exist. Brings `lightningcss` (MPL-2.0,
  a build tool, not shipped in the output).
- `vitest` 5.1.0: 2026-11-02, MIT, active. Tests.
- `eslint` 10.15.0: 2026-11-13, MIT, active. Linting.
- **Companions the named tools need** (remove any the owner objects to):
  - `@types/react` 19.3.0 and `@types/react-dom` 19.3.0 (MIT): TypeScript types for
    React;
  - `typescript-eslint` 8.72.2 (MIT), `@eslint/js` 10.0.1 (MIT),
    `eslint-plugin-react-hooks` 7.1.1 (MIT) and `globals` 17.14.0 (MIT): ESLint's
    TypeScript parser and rules, and the React hooks rules.

## Whole lock (241 packages: 13 not dev-only, 11 bundled into the site)

- Licences: MIT 184, Apache-2.0 17, ISC 11, MPL-2.0 12 (all `lightningcss`, build
  only), BSD-2-Clause 6, BSD-3-Clause 2, BlueOak-1.0.0 4 (`minimatch` and friends,
  permissive), 0BSD 2, OFL-1.1 2 (the fonts), CC-BY-4.0 1 (`caniuse-lite` data, build
  only). No GPL or AGPL.
- Every package in the lock is published on the npm registry with a hash.
- Of the 13 non-dev entries, `@types/react` and `csstype` are types only; 11 end up
  in `dist/`: `react`, `react-dom`, `scheduler`, `clsx`, `class-variance-authority`,
  `tailwind-merge`, `lucide-react`, `@radix-ui/react-slot`,
  `@radix-ui/react-compose-refs` and the two `@fontsource` packages.

## Updating

1. Pick a cutoff date at least two weeks ago.
2. `npm install --before=<date> --save-exact <package>` (or the whole set), in `web/`.
3. Read the changelog, run `npm run typecheck && npm run lint && npm test && npm run build`
   and `npm audit --audit-level=high`.
4. Update this file and open a pull request. Dependabot proposes npm updates weekly
   with a 14-day cooldown (#282), and Sentinel's `web` job checks each one (#243).
   Dependabot's PR may bump `typescript` to a major version only after
   `typescript-eslint` supports it (the `ignore` rule in `.github/dependabot.yml`).

## Checklist answers (docs/03 §8), for the set as a whole

- Maintained: yes for everything that is not "stable" above; the stable ones are tiny
  and dependency-free.
- Licence compatible: yes (see above; MPL-2.0 is file-level and build-only).
- Data leaving the machine: none; no telemetry, no CDN, fonts self-hosted.
- Self-hosted: static files served by Core; no Node process at runtime.
- Cost: free.
- Replaceable: yes; shadcn/ui components are source files in `web/`, not a library.
- Runs here: Node 26 on this PC; `engines` says Node 22 or newer.
- New privileged execution path: no. Build tools run only when the owner or CI builds;
  install scripts are off.
- Failure isolation: a build failure cannot affect Core, which only serves files.
