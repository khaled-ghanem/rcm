// One project, two builds (docs/ARCHITECTURE.md, "Web app"): `--mode site` makes the marketing site, `--mode app` the platform.
// VITE_TARGET is replaced at build time, so each build carries only its own half.
if (import.meta.env.VITE_TARGET === "site") void import("./site/main");
else if (import.meta.env.VITE_TARGET === "control") void import("./control/main");
else void import("./app/main");
