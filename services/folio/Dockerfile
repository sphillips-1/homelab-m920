FROM node:24-alpine
WORKDIR /app
RUN apk add --no-cache ffmpeg
COPY --chown=node:node package.json package-lock.json ./
RUN npm ci --omit=dev --no-audit --no-fund
COPY --chown=node:node server.mjs audiobook.mjs auth.mjs authentik.mjs downloader.mjs media-types.mjs \
  import-audiobooks.mjs storage-settings.mjs hardcover.mjs sources.mjs automation.mjs release-profiles.mjs \
  requests.mjs download-clients.mjs monitoring.mjs notifications.mjs folio-backup.mjs import-readarr.mjs ./
COPY --chown=node:node public ./public
RUN mkdir -p /data/media/.downloads && chown -R node:node /data
USER node
ENV FOLIO_HOST=0.0.0.0 FOLIO_DATA=/data
EXPOSE 6270
CMD ["node", "server.mjs"]
