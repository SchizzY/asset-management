FROM node:24-slim
RUN npm install -g pnpm@12.25.1
WORKDIR /srv/web
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
RUN pnpm install --frozen-lockfile
COPY . .
RUN pnpm build
# Listen on all interfaces (Docker sets HOSTNAME to the container id otherwise).
ENV NODE_ENV=production HOSTNAME=0.0.0.0 PORT=3000
USER node
EXPOSE 3000
CMD ["pnpm", "start", "-H", "0.0.0.0"]
