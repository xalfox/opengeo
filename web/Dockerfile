FROM node:22-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .

# Brand / feature flags baked into the SPA at build time.
ARG VITE_BRAND_NAME=Acme
ARG VITE_BRAND_DOMAIN=acme.example
ARG VITE_FEATURE_BRAND_INDEX=0
ENV VITE_BRAND_NAME=$VITE_BRAND_NAME \
    VITE_BRAND_DOMAIN=$VITE_BRAND_DOMAIN \
    VITE_FEATURE_BRAND_INDEX=$VITE_FEATURE_BRAND_INDEX

RUN npm run build

FROM nginx:1.27-alpine
# Template processed by the image's envsubst entrypoint: only defined env vars
# (AEO_API_KEY) are substituted; nginx runtime vars ($host, ...) are preserved.
COPY nginx.conf.template /etc/nginx/templates/default.conf.template
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80
