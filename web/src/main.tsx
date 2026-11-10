// One project, several builds (docs/ARCHITECTURE.md, "Web app"): `--mode site` makes the marketing site, `--mode control`
// Control, and `--mode app` the platform (`recovery` and `insights` are the platform with one service, shared/target.ts).
// VITE_TARGET is replaced at build time, so each build carries only its own part.
if (import.meta.env.VITE_TARGET === "site") void import("./site/main");
else if (import.meta.env.VITE_TARGET === "control") void import("./control/main");
else void import("./app/main");
