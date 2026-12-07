# 后端运行镜像
# 基础镜像来源可参数化：国内网络经 compose 传入 docker.1ms.run/library（见 docker-compose.yml），
# 国际环境用默认值 docker.io/library 即可
ARG BASE_REGISTRY=docker.io/library
FROM ${BASE_REGISTRY}/python:3.12-slim

WORKDIR /app

# 国内构建默认走清华 PyPI 镜像加速；可用 --build-arg PIP_INDEX_URL=https://pypi.org/simple 覆盖
ARG PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple

COPY pyproject.toml ./
COPY app ./app
RUN pip install --no-cache-dir -i ${PIP_INDEX_URL} .

# 迁移文件与运维脚本；放在 pip install 之后以保留依赖层缓存
COPY alembic.ini ./
COPY migrations ./migrations
COPY scripts ./scripts

# SQLite 数据目录与上传目录：都在 compose 挂载的 named volume 下，持久化
RUN mkdir -p /app/data/uploads
ENV DATABASE_URL=sqlite:////app/data/planner.db
ENV UPLOADS_DIR=/app/data/uploads

EXPOSE 8000
# 启动时先执行数据库迁移（保证 schema 与代码版本一致），再 exec 启动服务
# （exec 让 uvicorn 成为 PID 1，正确接收 docker stop 的 SIGTERM 信号）
CMD ["sh", "-c", "python -m alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port 8000"]
