# ═══════════════════════════════════════════════════════════════════
# STAGE 1: Build React
# ═══════════════════════════════════════════════════════════════════
FROM node:20-alpine AS builder

WORKDIR /build

# Copy package files dulu (layer cache).
# Skrip postinstall ikut disalin supaya worker PDF.js tersedia saat npm install.
COPY package*.json ./
COPY scripts/copy-pdf-worker.js ./scripts/copy-pdf-worker.js

RUN npm install --legacy-peer-deps --no-audit --no-fund

# Copy source & build
COPY . .

ARG REACT_APP_BACKEND_URL
ENV REACT_APP_BACKEND_URL=$REACT_APP_BACKEND_URL
ENV NODE_ENV=production
ENV GENERATE_SOURCEMAP=false

RUN npm run build

# Hapus file yang tidak perlu
RUN find build -name "*.map" -delete

# ═══════════════════════════════════════════════════════════════════
# STAGE 2: Nginx Standar (bukan unprivileged)
# ═══════════════════════════════════════════════════════════════════
FROM nginx:1.27-alpine AS runtime

LABEL org.opencontainers.image.title="LMS Frontend"
LABEL org.opencontainers.image.vendor="Dwijacode"

# Patch MIME types untuk .mjs (agar browser menerima MIME JavaScript yang benar)
RUN sed -i 's|application/javascript\( *\)js;|application/javascript\1js mjs;|' /etc/nginx/mime.types \
    && grep -q "mjs" /etc/nginx/mime.types


# Copy config
COPY nginx.conf /etc/nginx/conf.d/default.conf

# Copy build artifacts
COPY --from=builder /build/build /usr/share/nginx/html

HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
    CMD wget --quiet --tries=1 --spider http://127.0.0.1/health || exit 1

CMD ["nginx", "-g", "daemon off;"]