import type { NextConfig } from "next";

const config: NextConfig = {
  output: "standalone",
  poweredByHeader: false,
  async headers() {
    const headers = [
      // Nobody may show our pages inside theirs and trick a seller into a tap
      { key: "X-Frame-Options", value: "DENY" },
      { key: "Content-Security-Policy", value: "frame-ancestors 'none'" },
      { key: "X-Content-Type-Options", value: "nosniff" },
      { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
    ];
    return [{ source: "/:path*", headers }];
  },
  // Quote PDFs can be 5 MB
  experimental: { serverActions: { bodySizeLimit: "6mb" } },
};

export default config;
