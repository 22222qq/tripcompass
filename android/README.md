# 行程罗盘 · Android  companion 壳

一个极薄的 WebView 外壳：承载现有 Flask Web 应用，补上三个网页做不到的原生能力。
**Web 端代码一行不用改结构**，桥接脚本 `static/js/tcbridge.js` 在无桥接时自动降级。

## 为什么需要它

本届赛题要求「软件作品如在手机端展示须基于 Android 平台进行开发」。
同时赛题反复强调跨应用与系统级体验。这个壳不是为了把网页包一层装样子，
而是把三件事真正做进系统：

| 能力 | 网页版 | App 版 |
| --- | --- | --- |
| 出发播报 | 页面里看 | **系统通知**，不打开 App 也能收到 |
| 每日提醒 | 导出 `.ics` 文件 | **直接写入系统日历**并提前 5 分钟提醒 |
| 转发同行人 | 复制文本 | **系统分享**，调起微信等应用 |

## 编译与安装

1. 用 Android Studio 打开本目录（`android/`），等待 Gradle Sync 完成。
2. 手机开启「开发者选项 → USB 调试」，数据线连接电脑。
3. 点 Run，选择你的手机。
4. 首次打开会请求通知权限，点允许。

> 本机已安装 Android Studio Rabbit 3（D:\develop\android-studio）与 SDK（D:\develop\android-sdk），
> 工程已用 Gradle Wrapper 8.2 **实际编译成功**，APK 在
> `app/build/outputs/apk/debug/app-debug.apk`。
> 图形界面的首次启动与真机联调步骤见 [安装与联调指南](安装与联调指南.md)。

## 连接服务器

App 右上角菜单 →「设置服务器地址」。

- **真机**：和电脑连同一个 WiFi，填电脑的局域网 IP，默认
  `http://10.98.43.22:5000`。换网络后要重新查 IP。
- **模拟器**：填 `http://10.0.2.2:5000`（模拟器的主机地址，不是 `127.0.0.1`）。
- **演示现场**：建议直接用真机 + 手机热点让电脑连进去，避免和赛场 WiFi 隔离。

电脑上启动服务：`双击 start.bat`。App 只负责显示，规划逻辑仍在电脑端。

## 桥接接口（JS → 原生）

注入对象是 `window.TCBridge`，`static/js/tcbridge.js` 再包装成 `window.TC`：

| 方法 | 作用 |
| --- | --- |
| `TC.available()` | 是否在 App 内 |
| `TC.notify(title, body)` | 发系统通知 |
| `TC.calendar(title, location, startMs, endMs, desc)` | 写系统日历 |
| `TC.share(text)` | 系统分享 |
| `TC.toast(msg)` | 底部提示 |
| `TC.serverUrl()` | 当前服务器地址 |

网页侧只认 `window.TC`，不直接碰 `TCBridge`。这样将来换 Capacitor 或别的壳，网页不用动。

## 匿名评审注意

本工程的 `AndroidManifest.xml`、`strings.xml`、Java 源码中均**不含学校名与成员姓名**。
打包提交前请再全局搜一次，演示视频片头也不要出现。
