import type { NextConfig } from "next";

const backend = process.env.API_ORIGIN ?? "http://127.0.0.1:8000";
const isEvaluator = process.env.DELLIVERY_WEB_MODE === "evaluator";
const demoEnabled = process.env.NODE_ENV === "development" && process.env.DELLIVERY_EVAL_DEMO === "true";

const config: NextConfig = {
  poweredByHeader: false,
  devIndicators: false,
  async redirects() {
    return isEvaluator ? [
      { source: "/", destination: "/evaluate", permanent: false },
      { source: "/chat", destination: "/evaluate", permanent: false },
    ] : [];
  },
  async rewrites() {
    const path = isEvaluator ? "/api/eval/:path*" : "/api/:path*";
    return [
      ...(demoEnabled ? [{ source: "/api/demo-eval/:path*", destination: "http://127.0.0.1:8001/api/demo-eval/:path*" }] : []),
      { source: path, destination: backend + path },
    ];
  },
  async headers() {
    return [{
      source: "/:path*",
      headers: [
        { key: "X-Frame-Options", value: "DENY" },
        { key: "X-Content-Type-Options", value: "nosniff" },
        { key: "Referrer-Policy", value: "no-referrer" },
        { key: "Content-Security-Policy", value: "frame-ancestors 'none'; object-src 'none'; base-uri 'self'; form-action 'self'" },
      ],
    }];
  },
};

export default config;
