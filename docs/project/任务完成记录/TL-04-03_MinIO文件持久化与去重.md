# 任务完成记录：TL-04-03 MinIO 文件持久化与去重

> 负责人：杨英杰  
> 完成日期：2026-12-15  
> 分支：main  
> Commit Hash：`8f2fa15`  
> PR：课程项目主分支评审

## 1. 任务目标

把原先只计算哈希的文件上传接口升级为真实持久化流程：校验文件，写入 MinIO，记录 MySQL `files` 表，支持同批次去重和跨批次对象复用。

## 2. 完成内容

- 扩展 MinIO 封装：对象存在检查、字节上传、读取和删除；
- 上传接口要求 Bearer 登录；
- 支持 PDF、DOCX、Markdown；
- 校验扩展名、20 MB 限制和真实文件签名；
- 使用 SHA256 生成内容寻址 object key；
- 同批次重复文件返回已有记录和 `duplicate=true`；
- 跨批次相同文件复用同一个 MinIO 对象，但保留独立 `files` 记录；
- 新增简历批次创建、查询和批次文件列表接口；
- 文件元数据查询接口；
- 新增迁移 `20261215_0002`：
  - 删除 `files.object_key` 唯一索引；
  - 新增普通索引 `ix_files_object_key`；
  - 新增 `(batch_id, sha256)` 唯一约束；
- 新增文件上传和去重测试；
- 优化 Dockerfile 依赖缓存，新增 `requirements.lock`。

## 3. 设计和技术决策

### 3.1 内容寻址对象

MinIO object key 使用：

```text
resumes/{sha256前两位}/{sha256}.{ext}
```

相同内容得到相同 object key，跨批次可复用对象。

### 3.2 同批次去重

同一批次相同 SHA256 不再创建新文件记录，不重复上传对象，直接返回已有 `file_code` 和 `duplicate=true`。

### 3.3 跨批次复用

不同批次中的相同文件允许共享同一 MinIO 对象，但各自拥有独立 `files` 行，便于批次追踪。

### 3.4 文件签名校验

- PDF：前 1024 字节包含 `%PDF-`；
- DOCX：ZIP 中存在 `word/document.xml`；
- Markdown：必须为 UTF-8 且不含二进制空字节。

仅修改扩展名不能绕过校验。

### 3.5 原始文件访问边界

当前只提供文件元数据查询，不直接提供原始文件下载。原因是原始文件可能包含完整联系方式等敏感信息，下载权限和审计策略需要在后续敏感信息模块统一设计。

## 4. 新增接口

```text
POST /api/v1/files/upload
GET  /api/v1/files/{file_code}
POST /api/v1/resume-batches
GET  /api/v1/resume-batches/{batch_id}
GET  /api/v1/resume-batches/{batch_id}/files
```

上传接口必须携带：

```text
Authorization: Bearer <access_token>
```

## 5. 修改文件清单

| 文件或目录 | 修改说明 |
|---|---|
| `backend/app/core/storage.py` | MinIO 对象操作封装 |
| `backend/app/models/resume.py` | 文件表去重唯一约束和 object key 普通索引 |
| `backend/app/schemas/contracts.py` | 文件上传、文件记录和简历批次 Schema |
| `backend/app/services/files.py` | 文件校验、批次、去重、MinIO 和数据库持久化 |
| `backend/app/api/v1/routes/files.py` | 认证上传和文件元数据接口 |
| `backend/app/api/v1/routes/resume_batches.py` | 批次创建、查询和批次文件列表 |
| `backend/app/api/v1/router.py` | 挂载批次路由 |
| `backend/alembic/versions/20261215_0002_文件去重约束.py` | 去重约束迁移 |
| `backend/tests/test_files.py` | 上传、去重、跨批次复用和 401 测试 |
| `backend/Dockerfile` | 依赖锁提前安装，提升缓存复用 |
| `backend/requirements.lock` | 生产依赖精确锁定 |
| `docs/architecture/CONTRACTS.md` | 文件与批次契约更新 |

## 6. 测试与真实输出

### 单元和集成测试

```text
docker run --rm -v "D:\idea_workspace\resume-screening-agent\backend:/app" resume-screening-backend-test sh -c "ruff check app tests alembic && pytest -q"
```

实际输出：

```text
All checks passed!
..................                                                       [100%]
18 passed in 14.77s
```

### Alembic 迁移

```text
Running upgrade 20261215_0001 -> 20261215_0002, 文件去重约束
No new upgrade operations detected.
```

### 真实 MinIO 上传验证

```text
first_status             : stored
first_duplicate          : False
same_batch_duplicate     : True
same_file_id             : True
cross_batch_new_file     : True
cross_batch_same_object  : True
```

直接检查 MinIO 对象：

```text
exists= True
```

数据库记录：

```text
files 表：2 条记录
MinIO 对象：1 个对象
两个批次共享同一 object_key
```

## 7. 验收标准对照

| 验收项 | 完成情况 | 证据 |
|---|---|---|
| 上传文件写入 MinIO | 通过 | 对象列表和 `object_exists=True` |
| 文件记录写入 MySQL | 通过 | files 表 2 条记录 |
| 同批次重复文件去重 | 通过 | `duplicate=True` 且 file_id 相同 |
| 跨批次复用对象 | 通过 | 新 file_id、相同 object_key |
| 未登录上传返回 401 | 通过 | 单元测试 |
| 非法 PDF 和空文件拦截 | 通过 | 单元测试 |
| 批次接口可用 | 通过 | 真实上传自动创建批次 |
| 模型和迁移一致 | 通过 | `alembic check` |

## 8. 已知限制与风险

- 尚未提供原始文件下载接口，敏感文件访问策略待安全模块统一设计；
- 尚未实现文件删除和引用计数清理；
- 尚未实现病毒扫描或安全沙箱；
- 上传失败后的 MinIO 孤儿对象清理采用后续补偿任务处理；
- 前端上传页尚未携带登录 Token，需要后续登录页和 API 拦截器接入。

## 9. 未完成事项

- 岗位和岗位版本从内存 mock 切换为 MySQL；
- 筛选任务与结果从 mock 切换为 MySQL；
- 前端登录态与上传页 Bearer Token；
- 文件下载权限与审计。

## 10. AI 使用说明

使用 Codex 实现 MinIO 封装、文件校验、去重逻辑、批次接口、迁移、测试和文档。真实上传经过 FastAPI + MySQL + MinIO 联调验证，数据库和 MinIO 对象数量一致。

## 11. 后续建议

- 下一块实现 TL-04-04：岗位和筛选任务真实数据库持久化；
- 前端先完成登录页和请求拦截器，再恢复上传页联调；
- 后续实现 `GET /files/{file_code}/download` 时必须接入角色权限、掩码警示和审计。
