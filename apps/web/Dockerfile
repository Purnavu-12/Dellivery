FROM node:24-slim
WORKDIR /app
ENV NEXT_TELEMETRY_DISABLED=1
ENV API_ORIGIN=http://api:8000
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build
USER node
EXPOSE 3000
CMD ["npm", "start"]
