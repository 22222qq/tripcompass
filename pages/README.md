# 固定入口页（GitHub Pages）

## 为什么需要它

cpolar 免费版的隧道地址每次重启都可能变化，如果直接把隧道地址写进 APK 或发给评委，
地址一换就全部失效。这个页面提供一个**永不变化的入口**：

```
https://你的用户名.github.io/tripcompass/
```

评委和队友永远用这个地址。隧道地址变了，只需要改本页里的一行，
所有入口自动指向新地址，APK 和已发出去的链接都不用动。

## 上线步骤（约 5 分钟，一次性）

1. 打开 https://github.com 注册或登录
2. 右上角 `+` → **New repository**
   - Repository name：`tripcompass`
   - 选 **Public**（免费版 Pages 要求公开仓库）
   - 勾选 **Add a README file**
   - 点 **Create repository**
3. 进入仓库 → **Add file** → **Upload files**
4. 把本目录的 `index.html` 拖进去 → 点 **Commit changes**
5. 仓库 → **Settings** → 左侧 **Pages**
   - Source 选 **Deploy from a branch**
   - Branch 选 **main**，目录选 **/(root)**
   - 点 **Save**
6. 等 1～2 分钟，页面顶部会出现：
   `Your site is live at https://你的用户名.github.io/tripcompass/`

把这条地址发给评委即可。

## 换地址时怎么改（30 秒）

1. 打开仓库里的 `index.html`
2. 点右上角铅笔图标 **Edit**
3. 找到这一行（在 `<script>` 里，大约第 150 行）：
   ```js
   const TARGET = "https://23810fc.r66.cpolar.top";
   ```
   把引号里的地址换成隧道窗口里最新的 `https://xxxx.r66.cpolar.top`
4. 拉到底点 **Commit changes**
5. 等 30 秒刷新入口页即可

页面还内置了「手动填最新地址」的兜底输入框，会存在访问者本地，
即使忘记改 `TARGET`，对方也能自己填一次。

## 提醒

- GitHub Pages 在国内访问速度不稳定。如果评委打开困难，
  备选方案是 Gitee Pages（需实名）或 Cloudflare Pages。
- 入口页只做跳转，**真正的应用仍运行在你的电脑上**。
  电脑关机或隧道断开，入口页能打开，但点进去会连不上——这是正常现象，
  页面底部已经写明。
- 不要把 `.env`、数据库或任何含密钥的文件上传到这个公开仓库。
