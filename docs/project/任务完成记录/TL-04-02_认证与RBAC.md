# 任务完成记录：TL-04-02 JWT 认证与 RBAC 权限控制

> 负责人：杨英杰  
> 完成日期：2026-12-15  
> 分支：main  
> Commit Hash：`2190399`  
> PR：课程项目主分支评审

## 1. 任务目标

实现用户名密码登录、Access/Refresh Token、密码哈希、当前用户识别和 recruiter/reviewer/admin 三种角色权限控制，为后续业务接口鉴权提供统一依赖。

## 2. 完成内容

- 新增 bcrypt 密码哈希与校验；
- 新增 HS256 JWT 签发和校验；
- Access Token 默认 30 分钟；
- Refresh Token 默认 7 天；
- 令牌包含用户 ID、用户名、角色、令牌类型、唯一编号和过期时间；
- 新增登录、刷新、当前用户接口；
- 新增管理员用户列表、创建、修改角色、启停接口；
- 新增 Bearer Token 解析和 `require_roles` 依赖；
- 新增演示账号初始化脚本；
- 新增认证、刷新、401/403 和停用用户测试；
- 更新认证契约和 README 演示账号说明；
- 将开发默认 JWT 密钥调整到 32 字节以上。

## 3. 设计和技术决策

### 3.1 密码安全

- 数据库只保存 bcrypt 哈希；
- 不保存和返回明文密码；
- 停用用户不能登录；
- 错误密码统一返回 401，不区分用户是否存在。

### 3.2 双 Token

- Access Token 用于普通 API 认证，生命周期短；
- Refresh Token 只允许刷新接口使用；
- 使用 `type=access/refresh` 防止刷新接口接受 Access Token；
- 刷新后重新签发两种令牌。

### 3.3 RBAC

| 角色 | 权限 |
|---|---|
| recruiter | 招聘业务操作，普通用户权限 |
| reviewer | 审核和复核权限 |
| admin | 用户管理、后续权重/模型和审计管理 |

- 无令牌或无效令牌返回 401；
- 角色不符返回 403；
- `/users` 全部接口只允许 admin。

### 3.4 演示账号

- `recruiter / Recruiter@123`
- `reviewer / Reviewer@123`
- `admin / Admin@123`

脚本在生产环境会拒绝执行，避免把演示密码写入生产数据库。

### 3.5 当前鉴权范围

本轮只对 `/auth/me` 和 `/users` 等认证/管理员接口启用鉴权。已有岗位、任务、结果和 Agent mock 接口暂未强制鉴权，避免在登录页未完成时阻断前端联调；后续数据库接入时统一加上认证依赖。

## 4. 修改文件清单

| 文件或目录 | 修改说明 |
|---|---|
| `backend/app/core/security.py` | bcrypt、JWT 签发和校验 |
| `backend/app/core/config.py` | 开发 JWT 密钥长度修正 |
| `backend/app/schemas/auth.py` | 登录、Token、用户管理 Schema |
| `backend/app/schemas/contracts.py` | 新增 UserRole 枚举 |
| `backend/app/services/auth.py` | 用户认证和用户管理服务 |
| `backend/app/api/deps.py` | Bearer 解析和角色权限依赖 |
| `backend/app/api/v1/routes/auth.py` | 登录、刷新、当前用户接口 |
| `backend/app/api/v1/routes/users.py` | 管理员用户接口 |
| `backend/app/api/v1/router.py` | 挂载 auth/users 路由 |
| `backend/app/scripts/seed_users.py` | 演示账号初始化 |
| `backend/tests/test_auth.py` | 认证与 RBAC 集成测试 |
| `docs/architecture/CONTRACTS.md` | 认证和角色契约 |
| `README.md` | 演示账号与初始化说明 |

## 5. 接口、数据或配置变化

新增接口：

```text
POST  /api/v1/auth/login
POST  /api/v1/auth/refresh
GET   /api/v1/auth/me
GET   /api/v1/users
POST  /api/v1/users
PATCH /api/v1/users/{user_id}/role
PATCH /api/v1/users/{user_id}/status
```

新增环境安全要求：

```text
【需要你填写】本地 .env 中的 JWT_SECRET
JWT_SECRET 必须使用至少 32 字节的随机长密钥
```

开发默认密钥只用于本地测试。

## 6. 测试与真实输出

### 单元和集成测试

```text
docker run --rm -v "D:\idea_workspace\resume-screening-agent\backend:/app" resume-screening-backend-test sh -c "ruff format app tests alembic && ruff check app tests alembic && pytest -q"
```

实际输出：

```text
All checks passed!
.............                                                            [100%]
13 passed in 8.62s
```

### 真实 MySQL 登录验证

```text
已创建演示用户：recruiter (recruiter)
已创建演示用户：reviewer (reviewer)
已创建演示用户：admin (admin)
login_role                : recruiter
me_username               : recruiter
refresh_role              : recruiter
admin_user_count          : 3
recruiter_admin_forbidden : True
```

### 容器状态

```text
backend  healthy
worker   Up
mysql    healthy
redis    healthy
minio    Up
frontend Up
```

## 7. 验收标准对照

| 验收项 | 完成情况 | 证据 |
|---|---|---|
| 用户名密码登录 | 通过 | `/auth/login` 真实请求 |
| 数据库保存密码哈希 | 通过 | `users.password_hash` + bcrypt |
| Access Token 30 分钟 | 通过 | 配置和 Token 响应 |
| Refresh Token 7 天 | 通过 | 令牌签发和刷新测试 |
| Access/Refresh 类型隔离 | 通过 | 单元测试 |
| 无令牌返回 401 | 通过 | 单元测试 |
| recruiter 访问管理员接口返回 403 | 通过 | 单元测试和真实请求 |
| admin 可管理用户 | 通过 | 真实用户列表返回 3 人 |
| 停用用户不能登录 | 通过 | 单元测试 |
| 演示账号脚本幂等 | 通过 | 重复运行不会覆盖已有用户 |

## 8. 已知限制与风险

- Refresh Token 尚未保存数据库，不能主动吊销或检测重复使用；
- 认证功能还未接入前端登录页；
- 现有业务 mock 接口尚未全面加认证依赖；
- 演示密码公开在 README，只允许本地和课堂演示；
- 生产环境必须设置独立 JWT_SECRET，并更换演示密码。

## 9. 未完成事项

- TL-04-03：MinIO 文件持久化；
- 前端登录与 Token 自动刷新；
- 业务接口统一鉴权和对象级权限；
- Refresh Token 黑名单或令牌版本机制；
- 审计事件落库。

## 10. AI 使用说明

使用 Codex 编写认证、JWT、RBAC、演示用户脚本、测试和文档。人工确认了角色集合、Token 有效期、登录和管理接口范围；所有代码经过 Ruff、13 个测试和真实 MySQL 登录验证。

## 11. 后续建议

- 下一块实现 TL-04-03：上传文件写入 MinIO 并写入 `files` 表；
- 前端登录页复用 `/auth/login` 和 `/auth/me`；
- 业务接口接入 `get_current_user`；
- 审核接口接入 `require_roles(REVIEWER, ADMIN)`；
- 管理员接口继续使用 `require_roles(ADMIN)`。
