# AI Agent 项目 Docker 启动与部署流程

本文基于仓库当前的 `Dockerfile`、`docker-compose.yml`、`docker-compose.prod.yml`、`.env.example`、`Makefile` 和应用启动代码整理。

## 1. 整体部署图

```mermaid
flowchart TB
    A[".env.example"] -->|"cp 生成"| B[".env"]
    C["logs/ + storage/"] --> D
    B --> D["docker compose up -d --build"]
    D --> E["构建 ai-agent-course-api 镜像"]
    E --> F["启动 api 容器"]

    G["postgres 容器<br/>pgvector 0.8.6 / PG16"] -->|"pg_isready 通过"| F
    H["redis 容器<br/>Redis 7.4"] -->|"PING 通过"| F

    F --> I["Uvicorn 启动 app.main:app<br/>容器端口 8000"]
    F --> J["/api/v1/docker-deploy/health"]
    J -->|"同时检查 PostgreSQL 和 Redis"| K{"健康检查通过?"}
    K -->|"是"| L["Nginx 容器启动"]
    K -->|"否"| M["api 标记为 unhealthy<br/>Nginx 因依赖失败而不启动"]

    N["浏览器 / curl"] --> O["Nginx<br/>开发 8080 / 生产 80"]
    O --> I
    I --> P["PostgreSQL<br/>业务数据、会话数据"]
    I --> Q["Redis<br/>缓存、限流、状态"]
    I --> R["外部 LLM API<br/>DeepSeek / Qwen / OpenAI"]
    I --> S["宿主机 logs/ 和 storage/"]
```

核心链路可以概括为：

```text
配置准备
  -> 构建 API 镜像
  -> 启动 PostgreSQL 和 Redis
  -> 等待两者健康
  -> 启动 FastAPI API
  -> 健康检查脚本验证 API + PostgreSQL + Redis
  -> 等待 API 健康
  -> 启动 Nginx
  -> 客户端通过 Nginx 访问 API
```

## 2. 仓库中的部署文件

- `Dockerfile`：定义 Python 运行环境、依赖安装、非 root 用户、健康检查和 Uvicorn 启动命令。
- `docker-compose.yml`：开发环境默认编排，启动 API、PostgreSQL、Redis 和 Nginx。
- `docker-compose.prod.yml`：生产覆盖配置，隐藏 API、PostgreSQL、Redis 的宿主机端口，并让 Nginx 直接监听 80。
- `.env.example`：环境变量模板。实际配置需要复制为 `.env`。
- `deploy/postgres/init.sql`：数据库首次初始化时创建 pgvector 扩展和示例表。
- `deploy/scripts/docker-healthcheck.py`：容器内部调用健康接口，供 Docker 判断 API 是否健康。
- `deploy/nginx/default.conf`：Nginx 反向代理和流式响应配置。
- `Makefile`：把常用 Docker 命令封装成较短的目标。

## 3. 第一次启动

### 3.1 进入项目根目录

```bash
cd /Users/test/Desktop/python-aiagent/ai-agent-course/ai-agent-course
```

### 3.2 准备 `.env`

如果还没有 `.env`：

```bash
cp .env.example .env
```

`.env.example` 是模板，`.env` 是当前机器实际读取的配置。不要直接把真实密钥写入 `.env.example`。

需要重点检查和修改的配置：

```dotenv
APP_NAME=Enterprise AI Agent Platform
APP_ENV=development
APP_DEBUG=true
APP_PORT=8000

POSTGRES_DB=agent_db
POSTGRES_USER=agent_user
POSTGRES_PASSWORD=请替换为安全密码

DATABASE_URL=postgresql+asyncpg://agent_user:请替换为同密码@postgres:5432/agent_db
SYNC_DATABASE_URL=postgresql+psycopg://agent_user:请替换为同密码@postgres:5432/agent_db

REDIS_URL=redis://redis:6379/0

DEFAULT_LLM_PROVIDER=deepseek
DEFAULT_LLM_MODEL=deepseek-chat
DEEPSEEK_API_KEY=你的 DeepSeek API Key
```

需要注意：

- `postgres`、`redis` 是 Docker Compose 服务名。容器内的 API 通过这两个名字访问其他容器，不要改成 `localhost`。
- `POSTGRES_PASSWORD` 与两个数据库 URL 中的密码必须一致。
- 当前模板中的 `DEFAULT_LLM_PROVIDER=demo` 不能直接完成真实聊天。代码中的 LLM 工厂支持 `deepseek`、`qwen`、`openai`，需要调用模型时应改为对应 provider 并配置 API Key。
- 当前 `APP_PORT` 同时参与宿主机端口映射和容器内健康检查。保持 `APP_PORT=8000`；如果修改它，还需要同步调整 Compose 中的容器端口和 Uvicorn 启动端口。
- 生产环境必须替换默认数据库密码和 `dev-api-key-123`。

### 3.3 创建可写目录

```bash
mkdir -p logs storage
```

Compose 会将这两个目录挂载到 API 容器：

```text
宿主机 ./logs     -> 容器 /app/logs
宿主机 ./storage  -> 容器 /app/storage
```

因此容器重建后，日志和存储文件仍会保留。

## 4. API 镜像如何构建

执行：

```bash
docker compose build api
```

也可以使用：

```bash
make build
```

`Dockerfile` 的构建顺序如下：

1. 使用 `python:3.12-slim` 作为基础镜像。
2. 设置 Python 不生成 `.pyc` 文件、日志立即输出、pip 不保留缓存。
3. 将工作目录设为 `/app`。
4. 安装 `curl` 和 `netcat-openbsd`。
5. 先复制 `requirements.txt` 并安装依赖。
6. 再复制 `app` 和 `deploy`。这样只修改业务代码时，可复用前面的依赖安装缓存。
7. 创建 `/app/logs`、`/app/storage`。
8. 创建普通用户 `appuser`，并让其拥有 `/app`。
9. 切换到 `appuser`，避免应用以 root 身份运行。
10. 声明端口 8000，并设置容器健康检查。
11. 通过 Uvicorn 加载 `app.main:app`。

当前依赖较多，第一次构建需要下载 LangChain、LangGraph、ChromaDB、PyMuPDF 等大型依赖，耗时会明显长于只安装 FastAPI。

### 4.1 `.dockerignore` 的作用

构建上下文虽然被设置为项目根目录 `.`，但 `.dockerignore` 会排除：

- `.git`、虚拟环境、缓存和 `__pycache__`
- `.env` 和 `.env.*`
- `logs/*`、`storage/*`
- 数据库文件、IDE 配置

这样可以减小构建上下文，并避免把本地密钥和运行数据打进镜像。

## 5. 启动全部服务

开发模式：

```bash
docker compose up -d --build
```

或：

```bash
make up
```

参数含义：

- `up`：创建并启动 Compose 中定义的服务。
- `-d`：在后台运行。
- `--build`：启动前重新构建 API 镜像。

### 5.1 启动依赖顺序

```mermaid
sequenceDiagram
    participant DC as Docker Compose
    participant PG as PostgreSQL
    participant RD as Redis
    participant API as FastAPI API
    participant HC as 容器健康检查
    participant NG as Nginx

    DC->>PG: 启动并执行 init.sql
    DC->>RD: 启动并启用 AOF
    PG-->>DC: pg_isready 成功
    RD-->>DC: redis-cli ping 返回 PONG
    DC->>API: 数据库和 Redis 健康后启动
    API->>API: Uvicorn 加载 app.main:app
    HC->>API: 每 30 秒访问健康接口
    API->>PG: SELECT 1
    API->>RD: PING
    API-->>HC: status=ok
    DC->>NG: API 健康后启动
    NG-->>DC: Nginx 开始接收外部请求
```

Compose 中的依赖关系：

```yaml
api:
  depends_on:
    postgres:
      condition: service_healthy
    redis:
      condition: service_healthy

nginx:
  depends_on:
    api:
      condition: service_healthy
```

`depends_on` 只控制启动顺序，不会自动修复服务。如果 API 一直处于 `unhealthy`，Nginx 会因为依赖失败而不启动。

## 6. 代码层面的启动过程

容器启动命令是：

```text
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

代码执行过程：

1. `app/main.py` 创建 `FastAPI` 应用。
2. `Settings` 从 `.env` 读取应用、数据库、Redis 和 LLM 配置。
3. `setup_logging()` 初始化统一日志格式。
4. `register_middleware()` 注册请求追踪和耗时日志。
5. `register_exception_handlers()` 注册统一异常处理。
6. `api_router` 被挂载到 `/api/v1`。
7. 注册 `/` 根接口。
8. Uvicorn 开始监听容器内 8000 端口。

主要访问路径：

```text
/docs
  FastAPI Swagger 文档

/
  应用名称、环境和版本

/api/v1/health
  基础应用健康接口

/api/v1/docker-deploy/health
  同时检查 PostgreSQL 和 Redis

/api/v1/docker-deploy/config
  查看非敏感部署配置

/api/v1/chat
  普通聊天接口

/api/v1/chat/stream
  SSE 流式聊天接口
```

聊天接口会经过认证、限流、SQLAlchemy 数据库会话、Redis 客户端和 LLM Provider。调用时需要请求头：

```text
x-api-key: dev-api-key-123
x-user-id: demo-user
x-username: Demo User
```

正式环境必须替换默认 API Key，并接入真实的用户鉴权体系。

## 7. 各容器之间的连接关系

### 7.1 PostgreSQL

- 镜像：`pgvector/pgvector:0.8.6-pg16-bookworm`
- 容器名：`ai-agent-postgres`
- 开发端口：宿主机 `5432` -> 容器 `5432`
- 数据卷：`postgres-data`
- 健康检查：`pg_isready`

API 通过以下连接串访问：

```text
postgresql+asyncpg://agent_user:agent_password@postgres:5432/agent_db
```

`init.sql` 只在数据卷首次创建时执行。如果已经存在 `postgres-data`，再修改 `init.sql` 不会自动重新执行。

### 7.2 Redis

- 镜像：`redis:7.4-alpine`
- 容器名：`ai-agent-redis`
- 开发端口：宿主机 `6379` -> 容器 `6379`
- 数据卷：`redis-data`
- 持久化：`--appendonly yes`
- 健康检查：`redis-cli ping`

API 使用：

```text
redis://redis:6379/0
```

### 7.3 API

- 容器名：`ai-agent-api`
- 开发端口：宿主机 `${APP_PORT:-8000}` -> 容器 `8000`
- 日志目录：`./logs` -> `/app/logs`
- 存储目录：`./storage` -> `/app/storage`
- 网络：`ai-agent-network`

### 7.4 Nginx

- 镜像：`nginx:1.27-alpine`
- 容器名：`ai-agent-nginx`
- 开发端口：宿主机 `8080` -> 容器 `80`
- 生产端口：宿主机 `80` -> 容器 `80`
- 配置文件：`./deploy/nginx/default.conf`，以只读方式挂载

Nginx 将 `/`、`/api/v1/chat/stream` 和 `/api/v1/ai-performance` 转发到：

```text
http://api:8000
```

其中流式聊天接口关闭了 `proxy_buffering` 和 `proxy_cache`，避免 SSE 内容被缓冲；Nginx 等待后端的时间也延长到 1 小时。

## 8. 健康检查如何工作

Dockerfile 中：

```dockerfile
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python /app/deploy/scripts/docker-healthcheck.py || exit 1
```

含义：

- 容器启动后等待 20 秒再开始检查。
- 每 30 秒检查一次。
- 每次最多等待 5 秒。
- 连续失败 3 次后标记为 `unhealthy`。

健康检查脚本访问：

```text
http://127.0.0.1:APP_PORT/api/v1/docker-deploy/health
```

该接口会：

1. 使用 psycopg 执行 PostgreSQL `SELECT 1`。
2. 使用 Redis 客户端执行 `PING`。
3. 两者都成功时返回 `status=ok`。

注意：健康检查只验证 API、PostgreSQL 和 Redis。外部 LLM API Key 是否正确、模型额度是否充足，不在这项检查范围内。

## 9. 启动后的验证

### 9.1 检查容器状态

```bash
docker compose ps
```

也可以使用：

```bash
make ps
```

期望状态：

- `ai-agent-postgres`：`Up (healthy)`
- `ai-agent-redis`：`Up (healthy)`
- `ai-agent-api`：`Up (healthy)`
- `ai-agent-nginx`：`Up`

### 9.2 查看 API 日志

```bash
docker compose logs -f api
```

或：

```bash
make api-logs
```

### 9.3 直接访问 API

```bash
curl http://127.0.0.1:8000/
```

```bash
curl -s http://127.0.0.1:8000/api/v1/docker-deploy/health | python -m json.tool
```

也可使用：

```bash
make health
```

健康响应的核心结构：

```json
{
  "code": 0,
  "message": "success",
  "data": {
    "status": "ok",
    "database": {
      "status": "ok",
      "result": 1
    },
    "redis": {
      "status": "ok"
    }
  }
}
```

### 9.4 通过 Nginx 访问

```bash
curl -s http://127.0.0.1:8080/api/v1/docker-deploy/health | python -m json.tool
```

或：

```bash
make nginx-health
```

浏览器中可打开：

```text
http://localhost:8080/docs
```

### 9.5 测试聊天接口

先确保 `.env` 中的 LLM Provider、模型名称和 API Key 有效：

```bash
curl -X POST http://127.0.0.1:8080/api/v1/chat \
  -H "Content-Type: application/json" \
  -H "x-api-key: dev-api-key-123" \
  -H "x-user-id: demo-user" \
  -H "x-username: Demo User" \
  -d '{
    "messages": [
      {"role": "user", "content": "请用一句话介绍这个项目"}
    ],
    "model": "deepseek-chat",
    "temperature": 0.7,
    "stream": false
  }'
```

## 10. 日常操作命令

最常用的 `Makefile` 命令：

```bash
make init
```

复制 `.env` 并创建 `logs`、`storage`。

```bash
make up
```

重新构建并后台启动全部服务。

```bash
make logs
```

持续查看全部服务日志。

```bash
make restart
```

重启现有容器。该命令不会重新构建镜像，也不会重新读取已经创建容器的环境配置；修改代码或 `.env` 后应使用 `make up`。

```bash
make down
```

停止并删除容器、网络，但保留 PostgreSQL、Redis 数据卷以及绑定挂载的日志和存储目录。

Docker 原生命令与 Makefile 的对应关系：

```bash
docker compose up -d --build     # make up
docker compose ps                # make ps
docker compose logs -f api       # make api-logs
docker compose restart           # make restart
docker compose down              # make down
```

## 11. 生产模式启动

生产模式会同时加载：

```text
docker-compose.yml
docker-compose.prod.yml
```

启动命令：

```bash
make prod-up
```

等价于：

```bash
docker compose \
  -f docker-compose.yml \
  -f docker-compose.prod.yml \
  up -d --build
```

生产覆盖配置做了三件事：

1. API 改为 2 个 Uvicorn worker。
2. 设置 `APP_ENV=production`、`APP_DEBUG=false`。
3. 不再向宿主机暴露 API 8000、PostgreSQL 5432、Redis 6379；只让 Nginx 暴露宿主机的 80 端口。

生产访问入口：

```text
http://服务器地址/
http://服务器地址/docs
```

生产模式下不要再通过 8000、5432、6379 访问服务，这些端口只在 Compose 内部网络中开放。

生产启动前建议检查合并后的配置：

```bash
docker compose \
  -f docker-compose.yml \
  -f docker-compose.prod.yml \
  config --quiet
```

停止生产容器：

```bash
make prod-down
```

## 12. 更新代码或配置后怎么做

只修改 Python 业务代码，需要重新构建镜像：

```bash
docker compose up -d --build
```

只修改 `.env`，容器需要重新创建才能读取新环境变量：

```bash
docker compose up -d --force-recreate
```

修改 Nginx 配置后，先检查并重新加载：

```bash
docker compose exec nginx nginx -t
docker compose exec nginx nginx -s reload
```

修改 `requirements.txt` 后：

```bash
docker compose build --no-cache api
docker compose up -d
```

## 13. 常见故障定位

### 13.1 `container ai-agent-api is unhealthy`

先查看 API 日志：

```bash
docker compose logs --tail=200 api
```

再查看容器状态：

```bash
docker compose ps
docker inspect ai-agent-api --format '{{json .State.Health}}'
```

常见原因：

- `.env` 不存在或环境变量不完整。
- Python 导入失败，例如缺少依赖、配置文件字段不兼容。
- PostgreSQL 用户名、密码或 URL 不一致。
- Redis 不可用。
- 应用虽然启动，但健康接口执行数据库或 Redis 检查失败。

### 13.2 `dependency failed to start: container ai-agent-api is unhealthy`

这个报错通常表示 Nginx 在等待 API 健康，但 API 最终没有通过健康检查。应先修复 API，而不是只重启 Nginx。

```bash
docker compose logs --tail=200 api
docker compose up -d --build
```

### 13.3 API 正常但聊天失败

先确认健康接口是否正常，再检查：

- `DEFAULT_LLM_PROVIDER` 是否为 `deepseek`、`qwen` 或 `openai`。
- 对应 API Key 是否已写入 `.env`。
- 模型名称是否受支持。
- 服务器能否访问外部 LLM API。
- 是否携带 `x-api-key`、`x-user-id`、`x-username` 请求头。

### 13.4 `requirements.txt` 解析失败

行尾注释必须在 `#` 前保留空格：

```text
正确：sqlalchemy==2.1.9 #数据库访问
错误：sqlalchemy==2.1.9#数据库访问
```

错误写法会让 pip 把注释当成版本号的一部分。

### 13.5 初始化 SQL 没有再次执行

`deploy/postgres/init.sql` 只会在 PostgreSQL 数据卷为空时执行。若确实需要重新初始化：

```bash
make clean
make up
```

`make clean` 会删除 PostgreSQL、Redis 数据卷以及日志和存储文件，属于破坏性操作。执行前必须确认数据已备份。

## 14. 最短启动清单

```bash
cd /Users/test/Desktop/python-aiagent/ai-agent-course/ai-agent-course

# 1. 首次准备
test -f .env || cp .env.example .env
mkdir -p logs storage

# 2. 编辑配置
# 修改 .env 中的密码、LLM Provider、模型和 API Key

# 3. 校验 Compose
docker compose config --quiet

# 4. 构建并启动
docker compose up -d --build

# 5. 检查状态
docker compose ps

# 6. 检查完整健康链路
curl -s http://127.0.0.1:8080/api/v1/docker-deploy/health | python -m json.tool
```

最终应同时满足：

- PostgreSQL 和 Redis 为 `healthy`。
- API 为 `healthy`。
- Nginx 已经启动。
- 通过 `http://127.0.0.1:8080/api/v1/docker-deploy/health` 返回业务状态 `ok`。
- 聊天功能还需要额外验证外部 LLM 配置。
