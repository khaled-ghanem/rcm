FROM node:22-alpine AS build
WORKDIR /app
COPY package.json package-lock.json* ./
RUN npm install
COPY . .
# one address for both: the site at /, the platform at /app/ (on their own domains, build each with its own base)
RUN APP_BASE=/app/ VITE_APP_URL=/app npm run build

FROM nginx:1.27-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist/site /usr/share/nginx/html
COPY --from=build /app/dist/app /usr/share/nginx/html/app
EXPOSE 80
