# Author: 钱长友

# Computer Use Agent

一个基于 FastAPI + Playwright 的智能多会话天气查询系统，支持真正的并行处理、实时流式输出和浏览器自动化。

## 功能特性

### 1. 多会话管理
- 创建、切换、删除独立会话
- 会话数据持久化存储（SQLite）
- 会话历史记录保存
- 同时打开多个浏览器标签页，每个标签页独立会话

### 2. 并行处理架构
- **ProcessPoolExecutor**：每个天气查询任务在独立进程中执行
- **动态工作进程**：根据 CPU 核心数自动调整工作进程数量
- **真正并行**：多个查询任务同时执行，互不阻塞

### 3. 实时流式输出
- AI 回答逐字显示，打字机效果
- WebSocket 实时通信
- 进度状态实时推送

### 4. 浏览器自动化
- Playwright 驱动 Edge/Chrome 浏览器
- 自动打开搜索引擎搜索天气
- 自动截取搜索结果页面
- 多会话并发时自动打开多个独立浏览器窗口

### 5. Docker 容器化
- 多阶段构建，优化镜像体积
- 支持本地开发和生产部署
- 数据卷持久化（数据库、截图）

## 技术架构

```
┌─────────────────────────────────────────────────────────────┐
│                        前端 (index.html)                      │
│    - 多会话管理 UI                                            │
│    - WebSocket 实时通信                                       │
│    - 打字机效果展示                                            │
└─────────────────────────────────────────────────────────────┘
                              │
                        WebSocket
                              │
┌─────────────────────────────────────────────────────────────┐
│                    FastAPI 后端 (main_sync.py)                │
│    - WebSocket 连接管理                                       │
│    - 会话路由分发                                             │
│    - 进程池调度                                              │
└─────────────────────────────────────────────────────────────┘
                              │
                    ProcessPoolExecutor
                              │
        ┌─────────────────────┼─────────────────────┐
        ▼                     ▼                     ▼
┌───────────────┐     ┌───────────────┐     ┌───────────────┐
│  Process 1    │     │  Process 2    │     │  Process N    │
│ ┌───────────┐ │     │ ┌───────────┐ │     │ ┌───────────┐ │
│ │ Playwright│ │     │ │ Playwright│ │     │ │ Playwright│ │
│ │  Browser  │ │     │ │  Browser  │ │     │ │  Browser  │ │
│ └───────────┘ │     │ └───────────┘ │     │ └───────────┘ │
│ ┌───────────┐ │     │ ┌───────────┐ │     │ ┌───────────┐ │
│ │ OpenAI    │ │     │ │ OpenAI    │ │     │ │ OpenAI    │ │
│ │ API       │ │     │ │ API       │ │     │ │ API       │ │
│ └───────────┘ │     │ └───────────┘ │     │ └───────────┘ │
└───────────────┘     └───────────────┘     └───────────────┘
```

## 快速开始

### 环境要求
- Python 3.11+
- Edge/Chrome 浏览器
- Playwright（会自动安装浏览器）

### 安装依赖
```bash
cd computer-use-agent
pip install -r requirements.txt
playwright install chromium
```

### 配置 API Key
创建 `.env` 文件：
```env
OPENAI_API_KEY=your_api_key_here
```

### 启动服务
```bash
python main_sync.py
```

访问 http://localhost:8010

### 使用方法
1. 点击「新建会话」创建新会话
2. 在输入框输入「城市+天气」（如：北京天气）
3. 系统自动打开浏览器搜索并截图
4. AI 实时分析并流式返回天气信息
5. 切换左侧会话列表切换不同会话

## Docker 部署

### 构建镜像
```bash
docker-compose build
```

### 启动服务
```bash
docker-compose up -d
```

### 停止服务
```bash
docker-compose down
```

### 查看日志
```bash
docker-compose logs -f
```

## 目录结构

```
computer-use-agent/
├── main_sync.py              # 主服务入口
├── weather_agent_sync.py     # 天气查询核心逻辑
├── database_sync.py          # 数据库操作
├── index.html                # 前端界面
├── computer_use.db           # SQLite 数据库
├── screenshots/              # 截图存储目录
├── data/                     # 数据存储目录
├── Dockerfile                # Docker 镜像构建
├── docker-compose.yml        # Docker Compose 配置
├── requirements.txt          # Python 依赖
├── .env                      # 环境变量配置
└── README.md                 # 本文档
```

## API 端点

| 方法 | 路径 | 描述 |
|------|------|------|
| GET | `/` | 主页面 |
| GET | `/sessions` | 获取所有会话列表 |
| POST | `/sessions` | 创建新会话 |
| GET | `/sessions/{session_id}/messages` | 获取会话消息 |
| DELETE | `/sessions/{session_id}` | 删除会话 |
| GET | `/screenshot/{filename}` | 获取截图文件 |
| WebSocket | `/ws/{session_id}` | WebSocket 实时通信 |
| GET | `/health` | 健康检查 |

## 并发处理说明

### 使用案例：同时进行的并发会话

当一个任务正在运行时（如「搜索北京的天气」），可以从另一个会话同时提交另一个任务（如「搜索上海的天气」）。

**要求验证：**
- ✅ 两个请求同时（并行）处理
- ✅ 第二个任务不等待第一个任务完成才开始
- ✅ 不会顺序处理（排队）

**架构优势：**
- 每个任务在独立进程中执行
- 进程池自动管理工作进程生命周期
- 无需预先创建固定数量的工作进程
- 支持任意数量的并发会话

**日志验证示例：**
```
[PROCESS 1234] Starting weather search: city=北京
[PROCESS 5678] Starting weather search: city=上海
[PROCESS 1234] Step 1: Launching browser...
[PROCESS 5678] Step 1: Launching browser...
```

两个进程 ID 同时出现，说明任务真正并行执行。

## 环境变量

| 变量名 | 描述 | 默认值 |
|--------|------|--------|
| `OPENAI_API_KEY` | OpenAI API 密钥 | 必填 |
| `DOCKER_ENV` | 是否在 Docker 环境中运行 | false |
| `PYTHONUNBUFFERED` | 禁用 Python 输出缓冲 | 1 |

## 故障排除

### 浏览器无法启动
```bash
playwright install chromium
```

### 端口被占用
修改 `docker-compose.yml` 中的端口映射：
```yaml
ports:
  - "8011:8010"  # 改为 8011
```

### API Key 无效
检查 `.env` 文件中的 `OPENAI_API_KEY` 是否正确。

## License

MIT License
