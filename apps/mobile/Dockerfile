FROM node:26-bookworm-slim AS build
WORKDIR /app
COPY apps/mobile/package*.json ./
RUN npm ci --no-audit --no-fund
COPY apps/mobile/ ./
RUN npm run build

FROM caddy:2-alpine
COPY infra/Caddyfile infra/Caddyfile.http-test infra/inventory-routes.caddy /etc/caddy/
COPY --from=build /app/dist /srv
