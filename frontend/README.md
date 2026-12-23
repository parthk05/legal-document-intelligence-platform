# Frontend

React 19 + Vite + TypeScript 5.9, Tailwind 4, shadcn/ui, React Router, TanStack Query. See `CLAUDE.md` (Commands) and `DECISIONS.md` D-034.

```bash
pnpm install
pnpm dev        # http://localhost:5173, needs the API on http://127.0.0.1:8010 (VITE_API_URL overrides)
pnpm gen:api    # regenerate src/api/schema.d.ts from the running API
pnpm build && pnpm lint
```
