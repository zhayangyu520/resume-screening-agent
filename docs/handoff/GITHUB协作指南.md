# GitHub 协作指南（组员版）

## 0. 负责人邀请组员

负责人操作：

1. 打开仓库页面。
2. 进入 `Settings` → `Collaborators`。
3. 点击 `Add people`。
4. 输入组员的 GitHub 用户名或绑定邮箱。
5. 角色选择 `Write`，不要默认给 Admin。
6. 通知组员接受邮件或 GitHub 通知中的邀请。
7. 建议为 WP-01 至 WP-12 各创建一个 Issue，标题使用 `[WP-XX] 工作包名称`。
8. 如果仓库设置支持分支保护，建议保护 `main`：要求 Pull Request 合并，禁止直接推送。

组员没有接受邀请前，无法看到 Private 仓库。

---

> 仓库地址：https://github.com/zhayangyu520/resume-screening-agent  
> 推荐工具：GitHub Desktop  
> 负责人/技术负责人：杨英杰

## 0.1 Windows 安装并登录 GitHub CLI（可选）

如果组员使用命令行 Git，或者需要创建 Issue，可以安装 GitHub CLI。

### 1. 下载安装

1. 打开 GitHub CLI 最新版本页面：

```text
https://github.com/cli/cli/releases/latest
```

2. 下载 `gh_x.x.x_windows_amd64.msi`。
3. 双击安装包，按默认选项安装。
4. 关闭并重新打开 PowerShell。
5. 验证安装：

```powershell
gh --version
```

### 2. 如果 PowerShell 无法连接 GitHub

浏览器能访问 GitHub，但 `gh` 报网络超时，通常是因为命令行没有继承浏览器代理。

如果本地代理端口为 `7890`，在同一个 PowerShell 窗口设置：

```powershell
$env:HTTP_PROXY="http://127.0.0.1:7890"
$env:HTTPS_PROXY="http://127.0.0.1:7890"
```

如果代理软件使用其他端口，请替换为实际端口。代理环境变量只对当前 PowerShell 窗口有效；重新打开终端后需要重新设置，或者启用代理软件的 TUN/系统代理模式。

### 3. 登录 GitHub CLI

```powershell
gh auth login
```

依次选择：

```text
GitHub.com
HTTPS
Authenticate Git with your GitHub credentials? Yes
Login with a web browser
```

复制终端显示的一次性验证码，按 Enter 打开浏览器，登录 GitHub，粘贴验证码并授权。

### 4. 验证登录

```powershell
gh auth status
gh auth setup-git
```

看到类似内容表示成功：

```text
✓ Logged in to github.com account zhayangyu520
```

不要把 Token 发到群里或提交到仓库。

---

## 1. 先加入仓库

仓库建议保持 Private。负责人会在 GitHub 中邀请组员成为 Collaborator。

### 组员需要做

1. 注册或登录 GitHub。
2. 把 GitHub 用户名发给杨英杰。
3. 打开邮箱或 GitHub Notifications，接受仓库邀请。
4. 接受后打开：

```text
https://github.com/zhayangyu520/resume-screening-agent
```

如果看不到仓库，说明邀请还没有接受或权限没有生效，请先在群里反馈。

---

## 2. 安装和登录 GitHub Desktop

不熟悉命令行的组员优先使用 GitHub Desktop。

下载地址：

```text
https://desktop.github.com/
```

安装后：

1. 打开 GitHub Desktop。
2. 选择 `Sign in to GitHub.com`。
3. 使用收到邀请的 GitHub 账号登录。
4. 授权 GitHub Desktop 访问账号。

GitHub Desktop 自带 Git，不需要另外安装命令行 Git。

---

## 3. 克隆仓库

1. 打开 GitHub Desktop。
2. 选择 `File` → `Clone repository`。
3. 选择 `URL` 标签页。
4. 输入：

```text
https://github.com/zhayangyu520/resume-screening-agent.git
```

5. 本地路径建议选择：

```text
D:\idea_workspace\resume-screening-agent-你的名字拼音
```

不要覆盖负责人的本地目录。

6. 点击 `Clone`。

克隆完成后，仓库默认在 `main` 分支。

---

## 4. 认领工作包

认领采用微信群确认，GitHub Issue 用于后续跟踪：

1. 在微信群回复工作包编号，例如：`我认领 WP-02`。
2. 同时说明预计投入时间、当前不明确的问题和需要负责人提供的接口。
3. 负责人确认并在 GitHub Issue 中把你设为 Assignee。
4. 负责人更新 `工作包认领表.md`。
5. Issue 不需要重复评论认领信息；后续进展、阻塞和交付说明可以在 Issue 中补充。


---

## 5. 每次开发前先同步 main

1. 在 GitHub Desktop 左上角切换到 `main`。
2. 点击 `Fetch origin`。
3. 如果有更新，点击 `Pull origin`。
4. 确认工作区没有未提交改动。

不要直接在 main 上开发。

---

## 6. 创建自己的工作分支

分支命名：

```text
feat/WP-XX-姓名拼音
```

例如：

```text
feat/WP-02-zhangshuhan
feat/WP-05-duxuna
```

GitHub Desktop 操作：

1. 点击 `Current branch`。
2. 点击 `New branch`。
3. 输入分支名。
4. 确保基于 `main` 创建。
5. 点击 `Create branch`。
6. 点击 `Publish branch`，把分支推送到 GitHub。

---

## 7. 把项目说明和任务书交给 AI

只给 AI 提供：

```text
docs/handoff/00_项目总体说明_AI交接版.md
docs/handoff/tasks/WP-XX_对应任务书.md
```

不要一次把全部 12 个任务书交给 AI。

推荐开场提示词：

> 你现在是本课堂项目的开发助手。请先完整阅读《项目总体说明》和当前工作包任务书。你只能修改任务书允许的目录，不得修改禁止修改的文件，不得编造测试结果，不得提交密钥和真实个人信息。请先复述目标、输入输出、允许修改范围、验收标准和需要确认的问题。在我确认后再开始修改代码。

---

## 8. 开发过程中的硬性规则

### 必须做

- 每次修改前查看 `git status`。
- 只修改自己工作包允许的目录。
- 每次修改后查看 `git diff`。
- 运行任务书要求的测试命令。
- 保存真实测试输出。
- 遇到接口不明确时先问负责人。
- 提交前检查是否包含 `.env`、Token、密码和真实简历。

### 禁止做

- 直接向 `main` 推送。
- 强制推送 `git push --force`。
- 执行 `git reset --hard`。
- 删除其他人的文件。
- 修改数据库表、API 或共享 Schema 而不沟通。
- 提交 API Key、密码、Token、私人邮箱、真实电话或身份证号。
- 让 AI 编造测试通过。
- 用 AI 大规模重写整个仓库。

---

## 9. 提交代码

在 GitHub Desktop 中：

1. 检查 `Changes` 标签页。
2. 确认没有敏感文件。
3. 在左下角填写提交信息。
4. 点击 `Commit to feat/WP-XX-姓名拼音`。

提交信息必须全部使用中文：

```text
新增(WP-XX)：中文功能说明
修复(WP-XX)：中文修复说明
文档(WP-XX)：中文文档说明
测试(WP-XX)：中文测试说明
重构(WP-XX)：中文重构说明
构建(WP-XX)：中文构建配置说明
```

示例：

```text
新增(WP-02)：实现 PDF 和 DOCX 文档解析适配器
测试(WP-05)：补充硬性条件过滤单元测试
文档(WP-01)：新增虚构简历标注规范
```

禁止只写英文提交信息，例如 `feat(WP-02): add parser`。

任务完成后还必须创建详细完成记录：

```text
docs/project/任务完成记录/WP-XX_完成记录.md
```

完成记录模板：`docs/project/任务完成记录/任务完成记录模板.md`。没有完成记录不得标记任务完成。

---

## 10. 推送到 GitHub

1. 点击顶部 `Push origin`。
2. 如果分支第一次推送，点击 `Publish branch`。
3. 确认 GitHub 网页可以看到你的分支。

---

## 11. 创建 Pull Request

1. 打开仓库网页。
2. 点击 `Pull requests` → `New pull request`。
3. `base` 选择 `main`。
4. `compare` 选择自己的分支。
5. 填写 PR 模板：
   - 工作包编号；
   - 修改内容；
   - 修改文件；
   - 测试命令；
   - 测试结果；
   - 已知问题；
   - AI 使用说明。
6. 请求杨英杰 Review。
7. 不要在未审核时自行 Merge。

---

## 12. 代码评审和合并

负责人会检查：

- 是否只修改允许目录；
- 是否通过验收标准；
- 是否包含真实测试输出；
- 是否泄漏敏感信息；
- 是否改变共享接口；
- 是否存在未解决冲突。

评审通过后由负责人合并。组员不要直接删除分支，等合并确认后再删除。

---

## 13. 遇到冲突怎么办

如果 GitHub Desktop 提示冲突：

1. 不要点击强制覆盖。
2. 不要执行 `git reset --hard`。
3. 截图冲突文件或在群里说明。
4. 等负责人确认后再处理。

冲突处理优先级：

```text
先保留双方有效修改
再运行测试
最后由负责人审核
```

---

## 14. 如果误提交了敏感信息

立即做三件事：

1. 停止继续推送。
2. 在群里通知负责人。
3. 不要只删除文件后继续提交，因为 Git 历史仍然保留内容。

负责人需要处理历史记录并更换已经泄露的密钥。

---

## 15. 命令行方式（可选）

熟悉命令行的组员可以使用：

```bash
git clone https://github.com/zhayangyu520/resume-screening-agent.git
cd resume-screening-agent
git checkout main
git pull origin main
git checkout -b feat/WP-XX-name
git status
git add <允许修改的文件>
git commit -m "feat(WP-XX): summary"
git push -u origin feat/WP-XX-name
```

不要使用：

```bash
git push --force
git reset --hard
git add .
```

`git add .` 容易把临时文件或密钥加入提交，提交前必须检查。

---

## 16. 组员提交前检查清单

- [ ] 已接受 GitHub 邀请。
- [ ] 已从 main 创建自己的工作分支。
- [ ] 只修改允许目录。
- [ ] 已阅读项目总体说明和工作包任务书。
- [ ] 已运行任务书要求的测试。
- [ ] 已保存真实测试输出。
- [ ] 没有提交 `.env`、Token、密码或真实个人信息。
- [ ] 提交信息符合 `feat(WP-XX): ...` 格式。
- [ ] 已推送分支。
- [ ] 已创建 PR 并请求 Review。
- [ ] 已说明尚未解决的问题。
