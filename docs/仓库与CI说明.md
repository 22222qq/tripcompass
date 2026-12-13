# 仓库与 CI 说明

> 本仓库已完成 `git init` 并提交首版（170 个文件，约 25 MB）。本文说明**如何推到 GitHub**、**CI 跑了什么**、**红了怎么查**。

---

## 一、推到 GitHub（5 分钟，一次性）

### 1. 建空仓库

打开 https://github.com/new ，填：

| 项 | 填什么 |
|---|---|
| Repository name | `tripcompass`（也可用 `xingcheng-luopan`） |
| 可见性 | **Public**（Pages 免费，且申报材料需要可访问仓库） |
| Initialize with README | **不要勾**（本地已有提交，勾了会冲突） |
| .gitignore / license | 都不选 |

### 2. 先改提交身份

当前提交身份是占位值（`Lenovo <lenovo@example.com>`），**第一次推送前改成你自己的**：

```bash
cd "C:/Users/Lenovo/Desktop/行程罗盘"
git config user.name "你的名字或 GitHub 昵称"
git config user.email "你的GitHub注册邮箱"
```

想连历史提交一起改：

```bash
git commit --amend --reset-author --no-edit
```

### 3. 关联并推送

```bash
cd "C:/Users/Lenovo/Desktop/行程罗盘"
git remote add origin https://github.com/你的用户名/tripcompass.git
git push -u origin main
```

首次推送会弹出浏览器让你登录 GitHub 授权（Git Credential Manager）。**不要用密码**，GitHub 早已不接受密码推送。

### 4. 打开 Actions

推送成功后打开仓库的 **Actions** 标签页，会看到 `CI` 工作流自动开始跑：

- 两个任务：`测试 Py3.12`、`测试 Py3.13`
- 单次耗时约 1–2 分钟
- 结束后点进任一次运行，能看到 9 个步骤全绿，底部 **Artifacts → eval-report** 可下载评测报告

---

## 二、CI 到底验证了什么

```
密钥与隐私守卫 → 语法检查 → 单元测试(204) → 量化评测 → 十项门禁
```

| 步骤 | 作用 | 失败意味着 |
|---|---|---|
| 密钥与隐私守卫 | 检查 `.env`、`data/plans/` 有没有被提交 | 密钥泄漏，必须 `git rm --cached .env` 并**轮换 Key** |
| 语法检查 | 全部 `.py` 编译一遍 | 有语法错误，程序起不来 |
| 单元测试 | 204 个用例 | 某个功能被改坏了，日志里有具体用例名 |
| 量化评测 | 三套语料跑解析/规划，产出 `eval/report.md` | 语料跑不通 |
| 十项门禁 | 命中率、空白日、重复景点、库外景点、可复现性、降级 | 规划质量退步，**不能合入** |

CI **不联网、不读 Key**：测试里天气接口被桩掉，存档写临时目录，所以 clone 下来任何人都能复现同样的结果。

---

## 三、红了怎么查

1. 点开红的那个 job → 展开红的步骤 → 看最后 20 行
2. 常见原因对照：

| 现象 | 原因 | 处理 |
|---|---|---|
| `ModuleNotFoundError: No module named 'PIL'` | `requirements.txt` 漏了依赖 | 补 `pillow==x.y.z` 后再推 |
| `ImportError: cannot import name ...` | 模块改名但测试没跟着改 | 本地 `python -m unittest discover -s tests` 复现 |
| 门禁某项不达标 | 改了词表/规则导致质量退步 | 看 `eval/report.md` 哪一项掉下来 |
| `检测到 .env 被提交` | `.gitignore` 之前就 add 过 | `git rm --cached .env && git commit` |
| Windows 上大量换行改动 | CRLF 转换 | 已配 `.gitattributes`，`git add --renormalize .` |

**本地先跑一遍再推**，比在 CI 上等更快：

```bash
.venv\Scripts\python.exe -m unittest discover -s tests
.venv\Scripts\python.exe eval\run_eval.py && .venv\Scripts\python.exe eval\gate.py
```

---

## 四、建议开启的分支保护

仓库 → Settings → Branches → Add rule，针对 `main`：

- ✅ Require status checks to pass（选 `测试 Py3.12`、`测试 Py3.13`）
- ✅ Require a pull request before merging（自己一个人做可不开）
- ❌ 不要开 Require approvals（单人项目会把自己锁死）

作用：以后改坏了推不上去，而不是演示前一晚才发现。

---

## 五、关于体积与二进制

| 目录 | 体积 | 说明 |
|---|---|---|
| `static/img/` | 20 MB | 景点图片与首页大图，直接影响观感，**保留** |
| `data/全国著名景点知识库.csv` | 336 KB | 核心知识库，**必须入库** |
| `android/` | 766 KB | 只入源码与 Gradle wrapper，构建产物已忽略 |

总计约 25 MB，远低于 GitHub 单文件 100 MB / 仓库 1 GB 的限制，**不需要 Git LFS**。若后续图片涨到数百 MB，再考虑 LFS 或改走图床。

---

## 六、日常提交节奏（建议）

比赛期间按功能提交，别攒成一次巨型提交——申报材料里"工程规范"看的就是这个：

```bash
git add -A
git commit -m "feat: 截图识别加纯色图前置拦截，防模型幻觉"
git push
```

提交信息用「类型: 做了什么，为什么」，类型取 `feat / fix / docs / test / refactor / chore`。
