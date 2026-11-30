---
title: CDP 远控内网主机浏览器：让 AI 精确操作浏览器，不用 noVNC 猜坐标
date: 2026-11-22
cover: /img/posts/cdp-remote-control/cover.webp
desc: 内网双主机加 SSH 隧道加开机自启加复用通道的完整部署链路：CDP 读页面结构精确定位元素，替代 noVNC 像素猜坐标。两台主机实测跑通，含登录态、爬虫与三级链路。
summary: 实战复盘
why: CDP 远程部署的中文保姆级教程少，这套双主机链路是第一手实测，部署步骤与排障细节可直接复用
---

远程操作一台内网主机上的浏览器，让自动化程序去点按钮、填表单、跑爬虫，听起来简单，真动手才发现坑不少。常见的思路是 noVNC 加坐标点击，但对着截图猜坐标，可靠性撑不起正经的自动化任务。这篇文章复盘我最终跑通的方案：在 Kali 上用 CDP（Chrome DevTools Protocol）驱动本机 Chromium，通过 SSH 隧道从云端 VM 远程连进来，按页面结构精确定位元素。整套链路在两台内网主机上都实测通过，部署步骤和排障细节全部来自第一手操作，思路可复用。

## 为什么不用 noVNC：CDP 精确定位和像素猜坐标的区别

**noVNC 的本质是看图，CDP 的本质是读结构**，这两者的可靠性明显不在一个水平。

noVNC 的工作方式，是把远程桌面截成一张张图片传回浏览器，操作端再往回发鼠标坐标和键盘事件。也就是说，自动化程序想点一个"提交"按钮，得先知道那个按钮在截图里的像素位置，然后把坐标发过去。问题就出在这个坐标上：窗口挪了一下、分辨率变了一下、页面滚动了一点，坐标就全偏了。让程序对着一张随时会变的截图猜坐标，本质上就是在赌，点错是迟早的事。

CDP 走的是另一条路。Chromium 启动时开一个远程调试端口，驱动程序连上这个端口之后，拿到的是整个页面的结构信息——DOM 树、元素属性、选择器。想点按钮，就按选择器定位到那个按钮，然后对它发出点击指令；想填表单，就定位到输入框直接写入值。窗口怎么动、分辨率怎么变都不影响，因为定位依据是页面结构本身，不是像素位置。

所以本方案的最终形态很干脆：**不用 noVNC，只用 CDP**。

## 搭起来：有窗口 Chromium 与 CDP 9222

### 工具环境

| 项目 | 内容 |
| --- | --- |
| 控制端 | 云端 VM（Linux，workspace 持久） |
| 被控主机 1 | Kali（<Kali 内网 IP>，XFCE 桌面跑在 :0 上） |
| 被控主机 2 | 网关主机（<网关主机内网 IP>，Magpie 网关与管理页所在，下文简称 .68） |
| 浏览器 | Chromium 156（Kali：Chrome for Testing，Playwright 缓存里现成，零下载） |
| 驱动 | Kali 上 Python 版 Playwright 1.64.1，`connect_over_cdp` |
| CDP 端口 | 127.0.0.1:9222，仅监听本机回环，无密码 |
| 隧道 | wstunnel 的 SSH 端口转发，<隧道域名> |
| 测试页 | http://127.0.0.1:8901/ 的 Kali 本地表单测试页 |

**CDP 端口的安全性**要特别强调。9222 只绑在 127.0.0.1 上，无密码，本身不暴露公网；外部想连，必须经过 SSH 隧道。隔离完全靠隧道这层，端口本身永远不出本机回环。9222 无密码，本地任何进程都能连；启动参数放宽了 WebSocket 来源检查与沙箱；登录态存在 profile 目录。

**密码管理**也单独说一句：所有密码只存在一个本地专用的连接信息文件里，运行时由 expect 脚本去读，不写进任何脚本、命令行参数和文档。

### 步骤 1：确认浏览器现成，不下载

```bash
ls ~/.cache/ms-playwright/chromium-1248/chrome-linux64/chrome
python3 -c "import playwright" && echo "playwright ok"
```

### 步骤 2：起有窗口 Chromium

我写了个启动脚本 `~/cdp-chrome-start.sh`，核心就一条命令：

```bash
CHROME="$HOME/.cache/ms-playwright/chromium-1248/chrome-linux64/chrome"
export DISPLAY=:0
export XAUTHORITY="$HOME/.Xauthority"
nohup "$CHROME" --no-sandbox --disable-gpu --disable-dev-shm-usage \
  --window-size=1280,800 \
  --remote-debugging-port=9222 --remote-allow-origins='*' \
  --user-data-dir=$HOME/cdp-chrome-profile about:blank \
  > /tmp/chromium-cdp.log 2>&1 &
```

1. **幂等判断**：脚本自带检查，9222 已经通就直接返回，不会重复起第二个实例。
2. 配套停用脚本是 `~/cdp-chrome-stop.sh`。

验证 CDP 在监听，**必须在 Kali 本机执行**，控制端直接跑是连不上 9222 的：

```bash
curl -s http://127.0.0.1:9222/json/version
# 应回：{"Browser": "Chrome/156.0.8078.4", ...}
```

### 步骤 3：驱动验证

驱动脚本 `~/cdp-driver.py` 放在 Kali 上，用 Playwright 的 `connect_over_cdp` 接管：

```python
from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    browser = p.chromium.connect_over_cdp("http://127.0.0.1:9222")
    context = browser.contexts[0]
    page = context.new_page()  # 并行使用时一律 new_page，不用 pages[0]
    # 后续操作都走 page
```

1. **网关地址**：打开 `http://<网关主机内网 IP>:3425/`，页面正常加载。注意一点：无 Key 时网关所有路径都回 HTTP 401 的 JSON（`no API key was sent...`），这是网关的**正常回应**，不是故障——这个网关本来就没有任何 HTML 界面。
2. **本地表单测试页**：打开 `http://127.0.0.1:8901/`，在 `#name` 里填"黎羽"点 `#helloBtn`，页面显示"你好，黎羽"；在 `#q` 里填"CDP测试123"点提交，显示"已提交：CDP测试123"。

### 步骤 4：持久化部署

```
~/.config/autostart/cdp-chrome.desktop
  → ~/cdp-autostart.sh
    → 起浏览器 + 起测试页
```

先把浏览器和测试页都停掉，再跑自启入口，应回：

```
CDP up on 9222 (headed, window on :0)
```
## 复用通道：隧道加 SSH master，一键接通

### 隧道层：ws_tunnel_client.py

隧道客户端 `ws_tunnel_client.py` 把本地的 2222/2223 经 `<隧道域名>` 连到内网主机的 22 端口。

### 复用层：SSH ControlMaster

1. **master 的启动**：`master-ssh.sh` 用 `ssh -MNf` 显式启动 master，加 `ControlPersist=yes` 常驻后台。
2. **日常使用**：`kali-run.sh` / `68-run.sh` / scp 都带上 `ControlMaster=auto` + `ControlPath=%d/.ssh/cm-%r@%h:%p`。有 master 就走 master，免密；没 master 就走密码自动建连（expect 读连接信息文件）。

**关键坑**必须单独说：ControlPersist 的 master 不能靠在 `kali-run.sh` 里顺带建。必须用 `ssh -MNf` 显式启动——它 daemon 化、自成会话，才能活过 exec 结束。

### 日常操作

```bash
# 接通
bash ~/workspace/kali-tunnel/cdp-channel.sh start

# 看状态
bash ~/workspace/kali-tunnel/cdp-channel.sh status

# Kali 上跑命令
bash ~/workspace/kali-tunnel/kali-run.sh \
  'curl -s http://127.0.0.1:9222/json/version | head -3'

# .68 上跑命令
bash ~/workspace/kali-tunnel/68-run.sh 'ss -ltn | grep 7788'

# 不用了就断开
bash ~/workspace/kali-tunnel/cdp-channel.sh stop
```

管理页由 magpie-cli web 提供（7788），经 Caddy 前置（7789）对外，访问须带 ?k= 参数。

## 双主机复刻：一主一备与并行

2026-11-12，我把 Kali 上的整套方案完整复刻到了 .68，全流程测试跑通。两台共用同一条家里宽带出口，复刻的价值就两点：双机冗余 + 并行，一台忙另一台顶上。

关键差异对照：

| 项 | Kali | .68 |
|---|---|---|
| 桌面 / DISPLAY | XFCE / :0 | GNOME / :1 |
| XAUTHORITY | ~/.Xauthority | /run/user/1000/gdm/Xauthority |
| 浏览器 | Playwright 缓存 Chrome for Testing 156 | 系统 snap 版 Chromium 156 |
| 驱动 | Playwright 1.64.1 已装 | pip install --user 现装 1.65.1（不用 sudo） |
| 自启 | ~/.config/autostart/cdp-chrome.desktop | 同上 |
| 启动脚本 | — | 多 --no-first-run --no-default-browser-check |
| 控制通道 | 隧道 2222 | 隧道 2223 |

测试结果（2026-11-12）：9222 回 Chrome/156.0.8078.47；窗口 1280x736（实测尺寸）落在 :1；驱动测试 RESULT: OK（表单填"黎羽"→"你好，黎羽"，提交"CDP测试123"→"已提交：CDP测试123"，截图目检通过）；爬虫操作本地 6/6、滚动 3/3（滚动后 80 条，监听 8 个 API）；Turnstile 演示页一次通过（709 字符 token）；localStorage 重启后仍在；cookie 落盘后等 1 分钟重启能读回；自启模拟全停后 9222:200、8901:200 全回来。

角色分工（2026-11-12 我定的）：Kali 是攻击机，渗透工具、CTF、扫描流量都跑这台，风险偏高；.68 是网关机，流量干净，12 核 / 15G 内存，已连续运行 11 天。所以日常 .68 为主、Kali 为备，切换只需换 run 脚本（kali-run.sh ↔ 68-run.sh）和隧道端口（2222 ↔ 2223），登录态不互通，切主机要重登。

## 三级链路：国内站登录的标准方法

2026-11-13 我定的：国内站的登录、代操作一律按三级链路走，华为成长中心 + GitCode 是首个跑通案例。

1. **.68 CDP（主）**：2223 隧道 + 68-run.sh，Playwright 连 .68 的 9222，登录态在 .68 的 ~/cdp-chrome-profile。
2. **Kali CDP（备）**：2222 隧道 + kali-run.sh，连 Kali 的 9222，登录态在 Kali 的 ~/cdp-chrome-profile。
3. **云端浏览器任务（最后手段）**：前两级都不可用才用。

常驻标签页方法（复用已登录标签页，区别于 new_page 新开页）：新建标签页登录，做完不关，下次按 URL 找现有标签页复用，没有才新建。

双机同登实测（2026-11-13）：.68 先登华为账号（700 分、连续签到 5 天）、GitCode、博客走华为 SSO；Kali 后登同一账号，数据一致；回查 .68，三个站登录态全在，没被顶掉。结论：两台同登一个账号互不顶号，服务方允许多会话并发，每次登录发新 session/ticket，旧的不自动失效；出口 IP 相同只是让第二次登录不触发异地风控，不是共存原因；登录态不互通 ≠ 不能同登，profile 各存各的，每台单独登一次，登好后可同时在线。

登录分流规则（2026-11-11 我定的）：国内站走 CDP，两台都是家里宽带出口，和手机同 IP，不触发异地风控，适用研招网、学信网、QQ 邮箱、知乎、CSDN、阿里云、腾讯云、华为云、B 站等；国外站走云端浏览器，Claude、GitHub、Gmail、OpenRouter 继续走云端，Claude 养号必须走云端；风控严的站（淘宝、抖音、京东）先小范围试点；人机验证第一次没过就停下报告，不硬试；未列场景先问用户，不擅自选通道。

## 它还能干什么：登录态取 Cookie 与爬虫分流

浏览器能干的事和云端浏览器是同一套能力：打开网址、填表、点击、截图、取 DOM、勾选、执行 JS、读 Cookie（含 HttpOnly）、拖动、上传、下拉、滚动、悬停、键盘输入、看网络请求。

**取 Cookie**：`context.cookies()` 能读当前上下文全部 Cookie，含 HttpOnly。实测 dumate.baidu.com/app 页共 25 个、HttpOnly 8 个，而 `document.cookie` 只看得见 5 个。只取名字、域名、标志，值不打印、不落盘，按密码对待。值只写进网关配置，中转临时文件用后删除，正本只留在网关的 plugin-auth.json 里。实战是 DuMate 188 号接网关：CDP 登录后直接取 Cookie，全程不用手动复制，网关最小化测试 1+1 回 2 即通（61 tokens，3.3 秒）。

**爬虫分流**：静态页走 Scrapling（轻量爬虫库），要 JS 渲染、登录态、过验证的走 CDP 真浏览器。Scrapling 实测并发 10 页 100 条 1.5 秒，断点续跑 30+70=100，自动限速约 4-5 秒。CDP 实测：JS 渲染页取 10 条名言并截图、Turnstile 一次通过（709 字符 token）、无限滚动 10 条变 100 条（Kali；.68 为 80 条）、网络监听直接拿 API（Kali 滚动过程捕获 18 个 API）。

**登录细节**：表单常在 iframe 里——百度登录在 login.bce.baidu.com 的 iframe，要用 `page.frames` 按 URL 找 frame 再操作；modal 没关别点背后按钮；协议勾选框可能多个，同一 iframe 里 5 个 checkbox 只有 1 个可见，按 bounding box 宽高 > 0 挑；流程单次跑完，验证码约 5 分钟过期，拿到立即填、立即提交。

## 踩过的坑与复盘

- **Firefox ESR 102.8 headless 起不来**：卡 RenderCompositorSWGL framebuffer 报错，9222 始终没起。改走 Playwright 缓存的 Chromium 156，一次跑通。
- **2223 掉线**：Connection refused，重起 ws_tunnel_client.py，用 `ss -ltn` 确认监听再操作。
- **.68 首跑弹窗**：新 profile 弹"附加服务条款"，30 秒内 9222 不起。加 `--no-first-run --no-default-browser-check` 解决。
- **多次发码触发安全验证**：第一次没通过就停下来，改由人工处理，不硬试、不拿主号冒险。

## 总结

- CDP 读页面结构，noVNC 看截图猜坐标，两者可靠性差距大。
- `context.cookies()` 能拿到 HttpOnly，登录态交接不用人肉复制。
- 爬虫按"要不要 JS 和登录态"分流，能调 API 就不解析 DOM。
- iframe、modal、多选框是自动化登录的三大坑，逐个有解。
- 通道类故障先查状态再重启，比盲猜快得多。

---

以上，全文完。

最后认识一下，我是 Liyu，一名 AI 实践爱好者，会不定期记录我的学习过程，期待你的关注和分享。
