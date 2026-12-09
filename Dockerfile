# 使用官方 Python 3.12 精简版作为基础镜像，并将该构建阶段命名为 base。
FROM python:3.12-slim AS base

# 禁止 Python 生成 .pyc 缓存文件，避免在容器中产生不必要的文件。
ENV PYTHONDONTWRITEBYTECODE=1
# 让 Python 的日志立即输出，不保存在缓冲区中，便于实时查看容器日志。
ENV PYTHONUNBUFFERED=1
# 安装 Python 依赖时不保留 pip 下载缓存，减小最终镜像体积。
ENV PIP_NO_CACHE_DIR=1

# 将容器内的默认工作目录设为 /app，后续相对路径都以此目录为基准。
WORKDIR /app

# 刷新软件包列表，并安装 curl 和 netcat-openbsd：
# curl 常用于访问 HTTP 接口，netcat 常用于检测网络端口。
# --no-install-recommends 避免安装非必要依赖；最后删除 apt 缓存以减小镜像。
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        curl \
        netcat-openbsd \
    && rm -rf /var/lib/apt/lists/*

# 先将依赖清单复制到容器中，以便充分利用 Docker 构建缓存。
COPY requirements.txt .

# 升级 pip，并按照 requirements.txt 安装项目所需的 Python 依赖。
RUN pip install --upgrade pip \
    && pip install -r requirements.txt

# 将应用源码和部署相关文件复制到容器中。
COPY app ./app
COPY deploy ./deploy

# 创建日志和文件存储目录，供应用运行时写入数据。
RUN mkdir -p /app/logs /app/storage

# 创建无登录密码的普通用户 appuser，并把 /app 的所有权交给他。
# 后续使用非 root 用户运行应用，可降低容器被攻击后的安全风险。
RUN adduser --disabled-password --gecos "" appuser \
    && chown -R appuser:appuser /app

# 切换到普通用户 appuser，后续启动命令不再以 root 身份运行。
USER appuser

# 声明容器会监听 8000 端口。这主要是告诉使用者端口用途，并不会自动发布端口。
EXPOSE 8000

# 配置容器健康检查：
# 每 30 秒检查一次，单次超时 5 秒，启动后等待 20 秒再开始检查，
# 连续失败 3 次后把容器标记为不健康；检查逻辑由项目中的 Python 脚本执行。
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python /app/deploy/scripts/docker-healthcheck.py || exit 1

# 容器启动时运行 Uvicorn，加载 app.main 中的 FastAPI 应用 app，
# 监听所有网络接口的 8000 端口。
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
