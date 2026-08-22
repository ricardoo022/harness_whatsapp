import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Produces a Docker-optimized build (copies only what's needed to run)
  output: "standalone",
};

export default nextConfig;
