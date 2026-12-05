import type { NextConfig } from "next";

// Browser calls go to same-origin /api/*, which the Next.js server forwards to
// FastAPI. Cookies therefore stay first-party (no CORS, SameSite=Lax works).
// Resolved when the server starts / the image is built.
const apiInternalUrl = (process.env.API_INTERNAL_URL ?? "http://127.0.0.1:8000").replace(/\/$/, "");

const nextConfig: NextConfig = {
  cacheComponents: true,
  partialPrefetching: true,
  // Local CPU Ollama inference on qwen3:8b can take 30-90s on cold load or multi-step
  // email extraction; raise the rewrite proxy timeout above Next.js's 30s default.
  experimental: {
    proxyTimeout: 180_000,
  },
  // Self-contained server bundle for the Docker image only (see Dockerfile).
  output: process.env.NEXT_STANDALONE === "1" ? "standalone" : undefined,
  poweredByHeader: false,
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${apiInternalUrl}/api/:path*` }];
  },
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
