# Multi-stage Dockerfile for the Admin Panel (Next.js).
# Produces a lean image using Next.js standalone mode.
#
# Usage:
#   docker compose up -d frontend

# ---- 1. Install dependencies ----
FROM node:22-alpine AS deps

WORKDIR /app

# Copy only dependency files to leverage Docker cache
COPY package.json package-lock.json* ./
RUN npm ci

# ---- 2. Build the application ----
FROM node:22-alpine AS build

WORKDIR /app

# Copy dependencies installed in the previous stage
COPY --from=deps /app/node_modules ./node_modules
COPY . .

# Produces the standalone build (configured in next.config.ts)
RUN npm run build

# ---- 3. Final image (only what's needed to run) ----
FROM node:22-alpine AS runtime

WORKDIR /app

# Creates a non-root user for security
RUN addgroup --system --gid 1001 nodejs && \
    adduser --system --uid 1001 nextjs

# Copy static assets and the standalone server
COPY --from=build /app/public ./public
COPY --from=build --chown=nextjs:nodejs /app/.next/standalone ./
COPY --from=build --chown=nextjs:nodejs /app/.next/static ./.next/static

USER nextjs

EXPOSE 3000

ENV PORT=3000
ENV HOSTNAME="0.0.0.0"

# Starts the Next.js standalone server
CMD ["node", "server.js"]
