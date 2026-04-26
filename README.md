# Video Gateway

> 统一的视频/图片生成网关服务。对外提供一套标准化的 REST API，屏蔽底层各家厂商的差异，内部实现多账号资源池管理和智能调度。

---

## 架构设计

### 系统架构

```
┌──────────────────────────────────────────────────────────────────┐
│                         Client Applications                      │
└────────────────────────────┬─────────────────────────────────────┘
                             │
                             ▼
┌──────────────────────────────────────────────────────────────────┐
│                    Video Gateway (FastAPI)                        │
│                                                                   │
│  ┌──────────────┐  ┌──────────────┐  ┌────────────────────────┐  │
│  │  REST API     │  │  Middleware  │  │   Scheduler Engine     │  │
│  │  Endpoints    │──│  Chain       │──│                        │  │
│  │  - /v1/generate│  │  Auth       │  │  ┌──────────────────┐ │  │
│  │  - /v1/tasks  │  │  Logging    │  │  │  Load Balancer   │ │  │
│  │  - /v1/models │  │  CORS       │  │  │  - Weighted RR   │ │  │
│  └──────────────┘  └──────────────┘  │  │  - Least Loaded  │ │  │
│                                       │  │  - Lowest Latency│ │  │
│  ┌──────────────────────────────────┐  │  │  - Rate Aware   │ │  │
│  │       Task Manager               │  │  └────────┬─────────┘ │  │
│  │  Create / Query / Cancel tasks   │  │           │            │  │
│  └────────────┬─────────────────────┘  │  ┌────────▼─────────┐ │  │
│               │                        │  │  Circuit Breaker │ │  │
│  ┌────────────▼─────────────────────┐  │  └──────────────────┘ │  │
│  │       Provider Adapters          │  └────────────────────────┘  │
│  │  ┌──────┐ ┌──────┐ ┌──────┐     │                              │
│  │  │Kling │ │Runway│ │Luma  │ ...  │                              │
│  │  └──┬───┘ └──┬───┘ └──┬───┘     │                              │
│  └─────┼────────┼────────┼─────────┘                              │
│        │        │        │                                        │
│  ┌─────▼────────▼────────▼─────────┐                              │
│  │        Provider APIs            │                              │
│  │  (HTTP/HTTPS External Calls)    │                              │
│  └─────────────────────────────────┘                              │
│                                                                   │
│  ┌───────────────────────────────────────────────────────────┐    │
│  │              Background Workers                           │    │
│  │  ┌─────────────────┐  ┌──────────────────┐               │    │
│  │  │  Task Poller    │  │  Health Monitor  │               │    │
│  │  │  (poll provider │  │  (check account  │               │    │
│  │  │   task status)  │  │   health, reset  │               │    │
│  │  │                 │  │   rate counters) │               │    │
│  │  └─────────────────┘  └──────────────────┘               │    │
│  └───────────────────────────────────────────────────────────┘    │
│                                                                   │
│  ┌──────────────┐  ┌────────────────┐  ┌─────────────────────┐   │
│  │  Media       │  │  Webhook       │  │  Database (SQLite) │   │
│  │  Manager     │  │  Service       │  │  - Tasks           │   │
│  │  (download & │  │  (deliver      │  │  - Results         │   │
│  │   serve)     │  │   completion)  │  │                     │   │
│  └──────────────┘  └────────────────┘  └─────────────────────┘   │
└──────────────────────────────────────────────────────────────────┘
```

### 核心数据流

```
POST /v1/generate
    │
    ▼
Scheduler Engine ───► Load Balancer ───► Select Provider + Account
    │                                              │
    ▼                                              ▼
Task Manager ──────────► Provider Adapter ────────► External API
    │                       │                        │
    ▼                       ▼                        ▼
Database (status: pending)  ◄──── task_id ◄──── Submit Task
    │
    ▼  (background poller every 10s)
Task Poller ───► check_task(provider_task_id)
    │
    ├── COMPLETED ──► Media Manager (download) ──► Webhook Delivery
    ├── FAILED     ──► Update error, try failover
    └── RUNNING    ──► Update progress
```

---

## 支持的厂商 (14家)

| # | 厂商 | 适配器 | 能力 | 最大时长 | 异步模式 |
|---|------|--------|------|---------|---------|
| 1 | **Kling 可灵** (快手) | `kling.py` | text-to-video, image-to-video | 120s | POST → GET poll |
| 2 | **Runway Gen-4** | `runway.py` | text-to-video, image-to-video | 60s | POST → GET poll |
| 3 | **Luma Dream Machine** | `luma.py` | text-to-video, image-to-video | 5s | POST → GET poll |
| 4 | **Seedance** (字节跳动) | `seedance.py` | text-to-video, image-to-video | 12s | StartExecution → GET poll |
| 5 | **MiniMax Hailuo** | `minimax.py` | text-to-video, image-to-video | 6s | POST → GET poll |
| 6 | **WAN 万相** (阿里云) | `wan.py` | text-to-video, image-to-video, video-edit | 10s | POST (async header) → GET poll |
| 7 | **OpenAI Sora** | `sora.py` | text-to-video, image-to-video | 20s | POST → GET poll |
| 8 | **Google Veo 2** | `google_veo.py` | text-to-video, image-to-video | 8s | LRO pattern → GET poll |
| 9 | **CogVideoX** (智谱AI) | `cogvideo.py` | text-to-video, image-to-video | 10s | POST → async-result poll |
| 10 | **PixVerse** | `pixverse.py` | text-to-video, image-to-video | 10s | POST → GET poll |
| 11 | **Pika Labs** | `pika.py` | text-to-video, image-to-video | 6s | Sync / webhook |
| 12 | **Midjourney** | `midjourney.py` | text-to-image, image-to-image | 60s | POST imagine → fetch poll |
| 13 | **ComfyUI** (自建) | `comfyui.py` | text-to-image, image-to-image | 30s | POST prompt → history poll |
| 14 | **Stability AI** | `stability.py` | text-to-image, image-to-image | 10s | Sync (SD3) |

---

## 快速开始

### 方式一：Docker Compose（推荐）

```bash
# 1. 克隆并进入目录
cd video-gateway

# 2. 配置环境变量（编辑 .env 或 config.yaml）
cp .env.example .env
# 编辑 .env 填入你的 API Key

# 3. 启动服务
docker-compose up -d

# 4. 验证
curl http://localhost:8000/health
# {"status":"ok","service":"video-gateway"}
```

### 方式二：本地开发

```bash
# 1. 创建虚拟环境
python -m venv venv
source venv/bin/activate  # Windows: venv\Scripts\activate

# 2. 安装依赖
pip install -r requirements.txt

# 3. 配置
cp .env.example .env
# 编辑 config.yaml 填入你的 API Key

# 4. 启动
python -m app.main
# 或
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

---

## API 文档

### 1. 提交生成任务

```http
POST /v1/generate
Authorization: Bearer <your-api-key>
Content-Type: application/json

{
    "model": "kling-v2.6",
    "prompt": "A beautiful sunset over mountains, cinematic quality",
    "task_type": "text-to-video",
    "aspect_ratio": "16:9",
    "duration": 5,
    "webhook_url": "https://your-server.com/webhook"
}
```

**响应：**

```json
{
    "id": "a1b2c3d4-...",
    "status": "pending",
    "message": "Task submitted successfully",
    "task": {
        "id": "a1b2c3d4-...",
        "provider": "kling",
        "model": "kling-v2.6",
        "status": "pending",
        "request": { ... },
        "created_at": "2025-04-26T10:00:00",
        "media_urls": []
    }
}
```

### 2. 查询任务状态

```http
GET /v1/tasks/{task_id}
Authorization: Bearer <your-api-key>
```

**响应（已完成）：**

```json
{
    "id": "a1b2c3d4-...",
    "provider": "kling",
    "model": "kling-v2.6",
    "status": "completed",
    "progress": 100,
    "media_urls": ["http://localhost:8000/media/a1b2c3d4_0.mp4"],
    "created_at": "2025-04-26T10:00:00",
    "completed_at": "2025-04-26T10:02:30",
    "duration_ms": 150000
}
```

### 3. 取消任务

```http
DELETE /v1/tasks/{task_id}
Authorization: Bearer <your-api-key>
```

### 4. 列出任务

```http
GET /v1/tasks?status=running&limit=20&offset=0
Authorization: Bearer <your-api-key>
```

### 5. 获取可用模型

```http
GET /v1/models
Authorization: Bearer <your-api-key>
```

**响应：**

```json
{
    "models": [
        {
            "id": "kling/kling-v2.6",
            "provider": "kling",
            "name": "kling-v2.6",
            "capabilities": ["text-to-video", "image-to-video"],
            "max_duration": 120,
            "aspect_ratios": ["16:9", "9:16", "1:1"],
            "accounts_available": 2,
            "accounts_healthy": 1
        }
    ],
    "total_accounts": 15,
    "healthy_accounts": 12
}
```

### 6. 账号健康度

```http
GET /v1/accounts/health
Authorization: Bearer <your-api-key>
```

### 7. Prometheus 指标

```http
GET /metrics
```

### 8. 健康检查

```http
GET /health
```

---

## 智能调度引擎

### 负载均衡策略

| 策略 | 描述 | 适用场景 |
|------|------|---------|
| `weighted_round_robin` | 加权轮询（默认） | 通用场景，按权重分配 |
| `least_loaded` | 最少活跃任务 | 任务耗时差异大的场景 |
| `lowest_latency` | 最低平均延迟 | 对延迟敏感的场景 |
| `rate_limit_aware` | 速率限制感知 | 频繁触发限流的场景 |
| `random` | 随机选择 | 测试/调试场景 |

在 `config.yaml` 中配置策略：

```yaml
load_balance_strategy: "least_loaded"
```

### 熔断器 (Circuit Breaker)

每个账号都有独立的熔断器，状态转换：

```
CLOSED ──(连续N次失败)──▶ OPEN ──(超时)──▶ HALF_OPEN ──(成功)──▶ CLOSED
                         ▲                                           │
                         └──────────(失败)───────────────────────────┘
```

配置：
```yaml
circuit_breaker:
  failure_threshold: 5       # 连续失败5次后熔断
  recovery_timeout: 30       # 30秒后尝试恢复
  half_open_max_requests: 3  # 半开状态下最多放行3个请求
```

### 故障转移 (Failover)

当选择的账号返回限流(429)或服务端错误(5xx)时，调度引擎自动：
1. 标记该账号为失败（熔断计数器+1）
2. 选择下一个健康账号重试
3. 如果同级厂商所有账号都失败，切换到其他厂商

### 速率限制

- **RPM** (Requests Per Minute)：每分钟最大请求数
- **Daily**：每天最大请求数
- 每分钟自动重置计数器
- 超过限制时自动路由到其他账号

---

## 多账号配置

每个厂商支持配置多个 API Key / 账号：

```yaml
providers:
  - name: "kling"
    enabled: true
    models:
      - name: "kling-v2.6"
        capabilities: ["text-to-video", "image-to-video"]
    accounts:
      - id: "kling-main"
        api_key: "${KLING_API_KEY_1}"
        api_secret: "${KLING_API_SECRET_1}"
        enabled: true
        weight: 10    # 权重，越高越优先
        rate_limit:
          rpm: 20     # 每分钟20次
          daily: 1000 # 每天1000次
      - id: "kling-backup"
        api_key: "${KLING_API_KEY_2}"
        api_secret: "${KLING_API_SECRET_2}"
        enabled: true
        weight: 5     # 备用账号权重较低
        rate_limit:
          rpm: 10
          daily: 500
```

API Key 通过环境变量注入（支持 `${VAR_NAME}` 语法），避免明文存储。

---

## 统一状态映射

| 网关状态 | 说明 | 映射的厂商原始状态 |
|---------|------|-----------------|
| `pending` | 等待处理 | submitted(Kling), PENDING(Runway), queued(Luma), NEW(Midjourney) |
| `running` | 生成中 | processing(Kling), RUNNING(Runway), dreaming(Luma), IN_PROGRESS(Midjourney) |
| `completed` | 完成 | succeed(Kling), SUCCEEDED(Runway), completed(Luma), SUCCESS(Midjourney) |
| `failed` | 失败 | failed(通用) |
| `cancelled` | 已取消 | cancelled/deleted |

---

## 统一参数映射

| 网关参数 | 类型 | 说明 | Runway对应 | Luma对应 | Kling对应 |
|---------|------|------|-----------|---------|----------|
| `prompt` | string | 提示词 | `promptText` | `prompt` | `prompt` |
| `model` | string | 模型名 | `model` | `model` | `model_name` |
| `aspect_ratio` | string | 宽高比 | `ratio` | `aspect_ratio` | `aspect_ratio` |
| `duration` | int | 时长(秒) | `duration` | `duration` (带s后缀) | `duration` |
| `image_url` | string | 输入图片 | `promptImage` | `keyframes.frame0.url` | `image_url` |
| `negative_prompt` | string | 负面提示 | - | - | `negative_prompt` |
| `fps` | int | 帧率 | - | - | - |
| `resolution` | string | 分辨率 | - | `resolution` | - |
| `seed` | int | 随机种子 | - | - | `seed` |
| `webhook_url` | string | 回调地址 | `webhookUrl` | `callback_url` | `callback_url` |

---

## 项目结构

```
video-gateway/
├── README.md                     # 本文档
├── docker-compose.yml            # Docker Compose 部署
├── Dockerfile                    # Docker 镜像构建
├── requirements.txt              # Python 依赖
├── config.yaml                   # 主配置文件
├── .env.example                  # 环境变量模板
├── prometheus.yml                # Prometheus 监控配置
│
├── app/
│   ├── main.py                   # FastAPI 入口 + 生命周期
│   ├── config.py                 # 配置加载 (YAML + 环境变量)
│   ├── database.py               # SQLAlchemy + SQLite 异步引擎
│   │
│   ├── models/
│   │   ├── enums.py              # 枚举 (TaskStatus, CircuitBreakerState, ...)
│   │   ├── schemas.py            # Pydantic 请求/响应模型
│   │   └── task.py               # Task ORM 模型
│   │
│   ├── api/
│   │   ├── routes.py             # REST API 路由
│   │   └── middleware.py         # Auth + 日志中间件
│   │
│   ├── providers/
│   │   ├── base.py               # 抽象基类 + ProviderRegistry
│   │   ├── factory.py            # 工厂函数
│   │   ├── kling.py              # 可灵适配器
│   │   ├── runway.py             # Runway 适配器
│   │   ├── luma.py               # Luma 适配器
│   │   ├── seedance.py           # Seedance 适配器
│   │   ├── minimax.py            # MiniMax Hailuo 适配器
│   │   ├── wan.py                # 阿里万相适配器
│   │   ├── sora.py               # OpenAI Sora 适配器
│   │   ├── google_veo.py         # Google Veo 2 适配器
│   │   ├── cogvideo.py           # 智谱 CogVideoX 适配器
│   │   ├── pixverse.py           # PixVerse 适配器
│   │   ├── pika.py               # Pika 适配器
│   │   ├── midjourney.py         # Midjourney 适配器
│   │   ├── comfyui.py            # ComfyUI 适配器
│   │   └── stability.py          # Stability AI 适配器
│   │
│   ├── scheduler/
│   │   ├── engine.py             # 调度引擎 (单例)
│   │   ├── load_balancer.py      # 负载均衡器 + AccountInstance
│   │   └── circuit_breaker.py    # 熔断器
│   │
│   ├── services/
│   │   ├── task_manager.py       # 任务生命周期管理
│   │   ├── media_manager.py      # 文件下载+本地存储
│   │   └── webhook.py            # Webhook 回调投递
│   │
│   └── worker/
│       ├── poller.py             # 后台任务轮询器
│       └── monitor.py            # 健康监控 (速率重置)
│
├── tests/
│   ├── conftest.py               # 测试夹具
│   ├── test_api.py               # API 端点测试
│   ├── test_scheduler.py         # 调度器测试
│   └── test_providers.py         # Provider Mock 测试
│
└── data/                         # 运行时数据 (SQLite, 媒体文件)
```

---

## 后台任务

### Task Poller
- 每10秒轮询所有 `running` 状态的任务
- 调用对应 Provider 的 `check_task()` 查询进度
- 任务完成时：下载媒体文件 → 更新数据库 → 投递 webhook
- 支持并发轮询（默认最多50个同时查询）

### Health Monitor
- 每60秒重置各账号的分钟级速率计数器
- 记录健康摘要日志
- 监控熔断器状态变化

---

## 监控与可观测性

### Prometheus 指标

```
GET /metrics
```

暴露的指标：
- `video_gateway_account_health`：账号健康状态 (0/1)
- `video_gateway_circuit_breaker`：熔断器状态 (0=closed, 1=half_open, 2=open)

### 日志

每个请求都会记录：`METHOD /path -> STATUS_CODE (DURATIONms)`

每个任务的创建、完成、失败都有结构化日志。

---

## 部署

### 带监控的完整部署

```bash
docker-compose --profile monitoring up -d
```

这会额外启动 Prometheus (端口9090) 和 Grafana (端口3000)。

### 健康检查

Docker 容器内置 healthcheck，每30秒检查一次 `/health` 端点。

---

## 开发指南

### 添加一个新的提供商

1. 在 `app/providers/` 下创建新文件（如 `newvendor.py`）
2. 继承 `BaseProvider` 并实现三个抽象方法：
   - `submit_task(request)` -> `(task_id, raw_response)`
   - `check_task(task_id)` -> `(TaskStatus, details)`
   - `cancel_task(task_id)` -> `bool`
3. 添加 `@ProviderRegistry.register("vendor-name")` 装饰器
4. 在 `app/providers/__init__.py` 中注册
5. 在 `config.yaml` 的 `providers` 中添加配置

```python
from app.providers.base import BaseProvider, ProviderRegistry
from app.models.enums import TaskStatus

@ProviderRegistry.register("newvendor")
class NewVendorProvider(BaseProvider):
    async def submit_task(self, request):
        # API 调用逻辑
        return task_id, response

    async def check_task(self, task_id):
        # 状态查询逻辑
        return TaskStatus.COMPLETED, {"media_urls": [...]}

    async def cancel_task(self, task_id):
        return True
```

---

## 许可

MIT License
