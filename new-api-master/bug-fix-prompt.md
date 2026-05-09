# Bug 修复与调试 Prompt

## 项目概述

你正在维护一个**驾校运营管理系统**，技术栈如下：

| 层级 | 技术 |
|------|------|
| 后端框架 | Flask 3.0.3 + Blueprints |
| ORM | SQLAlchemy + Flask-Migrate |
| 数据库 | SQLite（生产环境可切换 PostgreSQL） |
| 前端渲染 | Jinja2 SSR + HTMX 局部刷新 |
| WSGI 服务器 | waitress 3.0.2 |
| 部署 | Docker / Docker Compose |
| 测试 | pytest（unit / integration / e2e 三层） |

## 项目架构

```
repo/
├── app/
│   ├── __init__.py          # create_app() 工厂函数
│   ├── config.py            # 配置类（环境变量驱动）
│   ├── models.py            # 所有数据模型（Site/User/Trainee/Transaction/Review/Dispute/TaskItem 等）
│   ├── extensions.py        # db / migrate / csrf 初始化
│   ├── decorators.py        # login_required / permission_required
│   ├── permissions.py       # RBAC 角色-权限映射
│   ├── security.py          # before_request 钩子、会话超时、IP 获取
│   ├── site_scope.py        # 多站点租户隔离（apply_site_scope / same_site）
│   ├── immutability.py      # 审计日志/审核日志的 append-only 触发器
│   ├── routes/              # 路由层（仅做参数解析、权限校验、响应）
│   │   ├── auth.py          # 登录/登出
│   │   ├── users.py         # 用户管理
│   │   ├── sites.py         # 站点管理
│   │   ├── trainees.py      # 学员管理
│   │   ├── finance.py       # 财务（交易 CRUD、月结、去重、导入）
│   │   ├── reviews.py       # 评价（创建、审核、申诉、仲裁）
│   │   ├── tasks.py         # 任务中心
│   │   ├── dashboard.py     # 仪表盘 KPI
│   │   ├── exports.py       # 报表导出
│   │   ├── files.py         # 附件上传/下载
│   │   ├── notifications.py # 通知
│   │   ├── audit.py         # 审计日志查看
│   │   └── system.py        # /healthz 健康检查
│   ├── services/            # 业务逻辑层（核心规则集中于此）
│   │   ├── auth_service.py      # 认证、密码规则、强制重置
│   │   ├── finance_service.py   # 交易创建/更新/作废/冲正、月结、去重、导入
│   │   ├── review_service.py    # 评价创建、敏感词检测、速率限制
│   │   ├── task_service.py      # 任务 CRUD、筛选、分页、状态统计
│   │   ├── audit_service.py     # 审计日志写入
│   │   ├── notification_service.py # 通知推送/广播/聚合
│   │   ├── export_service.py    # CSV/Excel 导出
│   │   ├── file_service.py      # 附件存储
│   │   ├── dashboard_service.py # KPI 计算
│   │   └── seed_service.py      # 种子数据初始化
│   ├── templates/           # Jinja2 模板
│   └── static/              # CSS + HTMX 轻量脚本
├── migrations/              # Alembic 迁移脚本
├── scripts/
│   ├── init_db.py           # 数据库初始化（migrate + seed）
│   ├── compose_up.py        # Docker Compose 启动辅助（弱密码检测）
│   └── init_demo_data.py    # 演示数据初始化
├── tests/
│   ├── conftest.py          # pytest fixtures（app/client/login）
│   ├── unit/                # 单元测试
│   ├── integration/         # 集成测试
│   └── e2e/                 # 端到端测试
├── requirements.txt
├── Dockerfile
├── docker-compose.yml
└── pytest.ini
```

## 核心业务规则速查

### 认证与安全
- 密码规则：`^(?=.*\d)(?=.*[^A-Za-z0-9]).{12,}$`（至少 12 位，含数字+特殊字符）
- 会话超时：30 分钟无操作自动登出
- 登录锁定：连续 5 次失败锁定 15 分钟
- CSRF：全局启用，所有 POST 请求必须携带 `csrf_token`
- IP 获取：支持代理头 `X-Forwarded-For`（需配置 `TRUST_PROXY_HEADERS=true`）

### RBAC 角色权限
| 角色 | 核心权限 |
|------|----------|
| Admin | 全部权限（用户管理、财务全权限、审核、导出、系统配置） |
| Staff | 学员管理、财务（查看/创建/编辑/导入）、评价查看/创建、任务处理、导出 |
| Instructor | 仅查看自己的学员、创建笔记、创建评价、查看仪表盘、处理任务 |
| Auditor | 财务查看、评价审核、审计日志查看、导出 |
| Customer | 仅可通过公开渠道提交评价 |

### 财务模块
- **交易指纹去重**：基于 `payer_payee + amount + tx_date + location_id + payment_method` 的 SHA256
- **相似度检测**：`SequenceMatcher` 阈值 0.92
- **月结锁定**：已月结的月份不可修改/作废交易
- **版本快照**：每次编辑生成 `TransactionVersion` 记录
- **两阶段导入**：预览 → 确认，支持逐行错误提示
- **金额精度**：`Decimal(12, 2)`，四舍五入到分

### 评价模块
- **敏感词检测**：从 `data/sensitive_words.txt` 加载词库，命中则自动挂起（status=pending）
- **速率限制**：每用户每小时 3 条；公开提交每 IP 每小时 12 条
- **评价维度**：可配置启用/禁用（professionalism/punctuality/vehicle_condition/overall_score）
- **审核日志**：append-only，不可修改不可删除
- **申诉仲裁**：Dispute → DisputeStatement → ArbitrationRecord 三级流程

### 站点隔离（多租户）
- 所有业务表均包含 `site_id` 字段
- `apply_site_scope(query, model, user)` 自动过滤当前用户站点数据
- `same_site(record, user)` 校验记录归属
- 跨站点访问一律返回 403

### 任务中心
- 状态流转：pending → in_progress → resolved → closed
- 优先级：low / medium / high
- 事件驱动创建：账号注册、评价审核、申诉仲裁、报表生成
- 权限分层：view（查看自己的）→ update（处理）→ manage（管理全部）

## 调试工作流

### 1. 复现问题
```bash
# 运行全部测试，确认当前状态
cd 597/fullstack/repo
pytest -v

# 仅运行失败的测试
pytest --lf -v

# 运行特定测试文件
pytest tests/test_security_fixes.py -v

# 运行特定测试函数
pytest tests/test_security_fixes.py::test_blacklisted_user_review_submission_is_forbidden -v

# 带详细输出
pytest -v -s --tb=long
```

### 2. 定位问题层级
根据错误类型判断排查方向：

| 错误现象 | 优先排查 |
|----------|----------|
| 500 Internal Server Error | `app/services/` 业务逻辑层 |
| 403 Forbidden | `app/permissions.py` / `app/decorators.py` / `app/site_scope.py` |
| 400 Bad Request | `app/routes/` 参数校验 / CSRF |
| 302 重定向异常 | `app/security.py` before_request 钩子 / 会话管理 |
| 数据库约束错误 | `app/models.py` 模型定义 / `app/immutability.py` 触发器 |
| 数据不一致 | `app/services/finance_service.py` 事务边界 / commit 时机 |
| 模板渲染异常 | `app/templates/` Jinja2 语法 / 上下文变量缺失 |

### 3. 关键调试检查点

#### 认证链路
```
用户请求 → security.before_request → load_user_and_check_timeout()
  → 检查 session["user_id"]
  → 检查 user.is_active / is_blacklisted / site_id
  → 检查会话超时
  → 设置 g.current_user / g.current_site_id
```

#### 权限链路
```
路由 → @login_required → @permission_required("finance.create")
  → has_permission(user, permission)
  → ROLE_PERMISSIONS[user.role]
```

#### 站点隔离链路
```
路由 → apply_site_scope(Model.query, Model, g.current_user)
  → user_site_id(user) → model.site_id == user.site_id
```

#### 财务事务链路
```
路由 → create_transaction(actor, data)
  → _validate_tx_type / _validate_transaction_refs
  → _ensure_month_open
  → make_fingerprint → Transaction + TransactionVersion
  → log_action("finance.create")
```

### 4. 常见 Bug 模式

#### 模式 A：CSRF Token 缺失
- **症状**：POST 请求返回 400
- **原因**：表单未包含 `{{ csrf_token() }}` 或 AJAX 请求未携带 token
- **修复**：检查模板中 `_csrf.html` 的引入，或 JS 中从 meta 标签读取 token

#### 模式 B：站点隔离遗漏
- **症状**：用户 A 能看到用户 B 的数据
- **原因**：查询未调用 `apply_site_scope()`
- **修复**：在所有数据查询前添加 `apply_site_scope(Model.query, Model, g.current_user)`

#### 模式 C：月结后仍可修改
- **症状**：已月结月份的交易被修改
- **原因**：`_ensure_month_open` 未被调用或检查逻辑有误
- **修复**：确认 `is_month_closed(tx_date, location_id)` 在编辑/作废/冲正前被调用

#### 模式 D：审计日志未写入
- **症状**：关键操作无审计记录
- **原因**：`log_action()` 未被调用或 `db.session.commit()` 时机不对
- **修复**：在业务操作成功后调用 `log_action()` 并确保 commit

#### 模式 E：事务版本不一致
- **症状**：`TransactionVersion.site_id` 与 `Transaction.site_id` 不匹配
- **原因**：创建版本时未传入 `site_id`
- **修复**：确保 `TransactionVersion(site_id=actor.site_id, ...)`

#### 模式 F：密码/敏感信息泄露到日志
- **症状**：审计日志中包含明文密码
- **原因**：`log_action` 的 detail 参数包含了原始表单数据
- **修复**：日志 detail 中只记录操作描述，不记录敏感字段值

#### 模式 G：HTMX 局部刷新返回完整页面
- **症状**：HTMX 请求返回了完整 HTML（含 `<!doctype html>`）
- **原因**：路由未检测 `HX-Request` 请求头
- **修复**：检查模板是否正确处理了 HTMX 请求的局部渲染

### 5. 数据库调试

```bash
# 直接查看 SQLite 数据库
sqlite3 instance/app.db

# 常用查询
.tables                          # 列出所有表
.schema transactions             # 查看表结构
SELECT * FROM audit_logs ORDER BY id DESC LIMIT 20;
SELECT * FROM transaction_versions WHERE transaction_id = <id>;
PRAGMA foreign_keys;             # 确认外键是否启用
PRAGMA trigger_list;             # 确认 append-only 触发器
```

### 6. 修复后验证清单

- [ ] 运行 `pytest -v` 确保全部测试通过
- [ ] 运行 `pytest --lf -v` 确认之前失败的测试已修复
- [ ] 检查修复是否引入新的安全漏洞（跨站访问、权限绕过、数据泄露）
- [ ] 确认审计日志正确记录了操作
- [ ] 确认站点隔离未被破坏
- [ ] 如果涉及 Docker，运行 `docker build -f Dockerfile .` 确认构建成功
- [ ] 如果涉及 API 变更，检查 `docs/api-spec.md` 是否需要更新

## 环境变量参考

| 变量 | 说明 | 示例 |
|------|------|------|
| `SECRET_KEY` | Flask 密钥（≥32 字符） | `uK_N2P2Jqg6nJYkV1H9bW4tWv3QnY5gPz2Lr8cF6mSxA1kD4` |
| `BOOTSTRAP_ADMIN_USERNAME` | 初始管理员用户名 | `bootstrap_admin` |
| `BOOTSTRAP_ADMIN_PASSWORD` | 初始管理员密码 | `BootstrapSecure@9842` |
| `DEMO_DEFAULT_PASSWORD` | 演示账号默认密码 | `DemoSecure@9842` |
| `PUBLIC_REVIEW_SUBMIT_TOKEN` | 公开评价提交令牌 | `pub-token-xxx` |
| `PUBLIC_REVIEW_SITE_TOKENS` | 按站点配置的公开令牌（JSON） | `{"1":"token-a","2":"token-b"}` |
| `ALLOW_GLOBAL_PUBLIC_REVIEW_TOKEN` | 允许全局令牌 | `true` / `false` |
| `TRUST_PROXY_HEADERS` | 信任代理头 | `true` / `false` |
| `TRUSTED_PROXY_CIDRS` | 受信任代理 CIDR | `127.0.0.0/8,10.0.0.0/8` |
| `TRUSTED_CLIENT_IP_HEADER` | 客户端 IP 头名称 | `X-Forwarded-For` |

## 注意事项

1. **不要修改 `migrations/` 中的已有迁移脚本**，如需变更数据库结构请创建新的迁移
2. **所有业务规则变更必须在 service 层进行**，不要在 route 层直接操作数据库
3. **审计日志表（audit_logs）和审核日志表（moderation_logs）是 append-only**，不可执行 UPDATE/DELETE
4. **SQLite 外键默认关闭**，`extensions.py` 中通过 `PRAGMA foreign_keys=ON` 在每次连接时启用
5. **测试使用临时目录**，不会污染开发数据库
6. **`compose_up.py` 中的弱密码/弱密钥检测**在 Docker 启动时自动执行，修复安全相关 bug 时需同步更新
