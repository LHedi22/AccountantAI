import type { NextConfig } from "next";

// The browser only ever talks to this site. Requests to /v1 are passed on to the API,
// so the session cookie stays on one origin. Read at build time, and again by lib/api.ts at run time.
const api = process.env.API_URL ?? "http://127.0.0.1:8000";

const config: NextConfig = {
  output: "standalone",
  poweredByHeader: false,
  rewrites: async () => [{ source: "/v1/:path*", destination: `${api}/v1/:path*` }],
  headers: async () => [
    {
      source: "/:path*",
      headers: [
        { key: "X-Frame-Options", value: "DENY" },
        { key: "X-Content-Type-Options", value: "nosniff" },
        { key: "Referrer-Policy", value: "same-origin" },
      ],
    },
  ],
};

export default config;
