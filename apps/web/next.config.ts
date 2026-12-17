import type { NextConfig } from "next";

const config: NextConfig = {
  output: "standalone",
  transpilePackages: ["@docintel/api-types"],
  experimental: {
    // Per request, held in memory. Next truncates larger bodies.
    middlewareClientMaxBodySize: "1gb",
  },
};

export default config;
