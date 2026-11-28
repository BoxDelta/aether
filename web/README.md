# AETHER web UI

React, TypeScript and Tailwind, built by Vite into static files (ADR-034). There is no
Node process at runtime: Core serves `web/dist/`. Look and feel come from the approved
Design System in `../docs/design-system/`; `src/theme.css` maps its tokens into
Tailwind (and removes Tailwind's own colours, type sizes, fonts and radii), and
`src/theme.test.ts` fails if a value differs or a variable is missing or extra. Do not
add colours or sizes per screen; use the `space-*` spacing tokens, not Tailwind's
numeric scale.

Commands (fish, from `web/`):

```fish
npm ci                  # install exactly what package-lock.json says (scripts are off)
npm run dev             # dev server on 127.0.0.1
npm run build           # type check, then static files in dist/
npm run typecheck
npm run lint
npm test
npm audit --audit-level=high
```

Dependencies are reviewed in `../docs/web-dependencies.md`. Adding one needs the
owner's approval and an entry there.
