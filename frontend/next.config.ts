import type { NextConfig } from "next";

const config: NextConfig = {
  output: "standalone",
  poweredByHeader: false,
  // Quote PDFs can be 5 MB
  experimental: { serverActions: { bodySizeLimit: "6mb" } },
};

export default config;
