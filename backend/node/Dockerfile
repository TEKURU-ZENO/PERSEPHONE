# PERSEPHONE gateway: serves the dashboard and proxies compute calls. Build from the repository root:
#   docker build -f backend/node/Dockerfile .
FROM node:20-alpine

WORKDIR /app
COPY package.json package.json
COPY backend/node backend/node
COPY frontend/apps/dashboard frontend/apps/dashboard
COPY datasets/registry datasets/registry
COPY datasets/features datasets/features

RUN mkdir -p audit && chown node:node audit
USER node

EXPOSE 3000
CMD ["node", "backend/node/server.js"]
