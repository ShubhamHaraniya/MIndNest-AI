FROM node:22-alpine

RUN corepack enable
WORKDIR /app

# Install dependencies first so Docker can cache this layer.
# Installs are not frozen yet; switch to --frozen-lockfile once ui/pnpm-lock.yaml is trusted.
WORKDIR /app/ui
COPY ui/package.json ui/pnpm-lock.yaml ./
RUN pnpm install --no-frozen-lockfile

COPY ui ./
# Next.js bakes rewrite destinations in at build time, so the API address inside the compose
# network must be set before `pnpm build`.
ENV API_INTERNAL_URL=http://api:8000
RUN pnpm build

ENV NODE_ENV=production
EXPOSE 3000
CMD ["pnpm", "exec", "next", "start", "-H", "0.0.0.0", "-p", "3000"]
