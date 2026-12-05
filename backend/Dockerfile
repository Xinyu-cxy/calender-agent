# 后端运行镜像
FROM python:3.12-slim

WORKDIR /app

# 国内构建默认走清华 PyPI 镜像加速；可用 --build-arg PIP_INDEX_URL=https://pypi.org/simple 覆盖
ARG PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple

COPY pyproject.toml ./
COPY app ./app
RUN pip install --no-cache-dir -i ${PIP_INDEX_URL} .

# SQLite 数据目录：compose 中挂载 named volume 持久化
RUN mkdir -p /app/data
ENV DATABASE_URL=sqlite:////app/data/planner.db

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
