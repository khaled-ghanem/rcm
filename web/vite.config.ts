/// <reference types="vitest" />
import { defineConfig, loadEnv, type Plugin } from "vite";
import react from "@vitejs/plugin-react";

// RCM_API_TARGET points the dev proxy at another API port (e.g. when 8000 is taken).
declare const process: { env: Record<string, string | undefined> };
const target = process.env.RCM_API_TARGET ?? "http://localhost:8000";

/**
 * The preview a shared link shows on LinkedIn, WhatsApp or X (Open Graph and Twitter tags), from public/og-image.png.
 * Crawlers need absolute addresses: VITE_SITE_URL (the site's public origin, e.g. the demo server's) makes them so;
 * without it the image stays relative, which a browser reads but most crawlers do not.
 */
function shareTags(siteUrl: string): Plugin {
  const origin = siteUrl.replace(/\/+$/, "");
  const meta = (key: "property" | "name", id: string, content: string) => ({ tag: "meta", attrs: { [key]: id, content }, injectTo: "head" as const });
  return {
    name: "teriaq-share-tags",
    transformIndexHtml: () => [
      meta("property", "og:type", "website"),
      meta("property", "og:site_name", "Teriaq | ترياق"),
      meta("property", "og:title", "ترياق | استرد المطالبات المرفوضة في NPHIES قبل أن تنتهي مهلتها"),
      meta("property", "og:description", "كل بند مرفوض: يُرسل الآن، أو تنقصه ورقة واحدة، أو لا يستحق الاعتراض. ترياق يقول لك أيّها ويكتب الرد. Denied NPHIES claims, sorted and answered."),
      meta("property", "og:image", `${origin}/og-image.png`),
      meta("property", "og:image:width", "1200"),
      meta("property", "og:image:height", "630"),
      meta("property", "og:image:alt", "ترياق: استرداد المطالبات المرفوضة في NPHIES"),
      ...(origin ? [meta("property", "og:url", `${origin}/`)] : []),
      meta("name", "twitter:card", "summary_large_image"),
    ],
  };
}

// Two builds from one project (docs/ARCHITECTURE.md, "Web app"): `vite build --mode app` -> dist/app (the platform, also the demo),
// `vite build --mode site` -> dist/site (the marketing site, static). `.env.app` / `.env.site` set VITE_TARGET.
// APP_BASE serves the platform under a path (one address for both, e.g. the dev server: the site at /, the platform
// at /app/); on its own domain it stays "/".
export default defineConfig(({ mode }) => ({
  define: mode === "control" ? { "import.meta.env.VITE_TARGET": JSON.stringify("control") } : {},
  base: mode === "site" ? "/" : process.env.APP_BASE ?? "/",
  plugins: [react(), shareTags(loadEnv(mode, ".", "VITE_").VITE_SITE_URL ?? "")],
  server: { proxy: { "/v1": target, "/healthz": target } },
  build: { outDir: mode === "site" ? "dist/site" : mode === "control" ? "dist/control" : "dist/app", emptyOutDir: true },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
    globals: true,
  },
}));
