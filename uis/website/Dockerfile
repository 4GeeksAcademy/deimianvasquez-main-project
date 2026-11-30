FROM nginx/nginx-unprivileged:1.31-alpine

LABEL org.opencontainers.image.title="healthcore-website"

COPY index.html application.html i18n.js validation.js /usr/share/nginx/html/
COPY favicon.ico favicon.svg /usr/share/nginx/html/

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
  CMD wget -qO- http://127.0.0.1:8080/ >/dev/null || exit 1