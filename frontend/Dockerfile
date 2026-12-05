# 前端镜像：多阶段构建
# 阶段一用 node 编译出静态文件，阶段二只带 nginx + 产物 —— 镜像小、攻击面小
# BASE_REGISTRY：基础镜像来源，国内网络经 compose 传入 docker.1ms.run/library
ARG BASE_REGISTRY=docker.io/library
FROM ${BASE_REGISTRY}/node:22-alpine AS build
WORKDIR /app

# 国内构建默认走 npmmirror 加速；可用 --build-arg NPM_REGISTRY=https://registry.npmjs.org 覆盖
ARG NPM_REGISTRY=https://registry.npmmirror.com

# 先只装依赖再拷源码，利用 Docker 层缓存（package*.json 不变则不重装）
COPY package.json package-lock.json ./
RUN npm ci --registry ${NPM_REGISTRY}
COPY . .
RUN npm run build

FROM ${BASE_REGISTRY}/nginx:alpine
COPY --from=build /app/dist /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf
EXPOSE 80
