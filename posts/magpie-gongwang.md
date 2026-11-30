---
title: Magpie 内网网关公网接入实战：Cloudflare Tunnel + 多 Key 隔离
date: 2026-11-06 23:35
desc: 内网的 Magpie 网关跑得好好的，手机上的 App 却够不着。这篇记录我把网关暴露到公网的全过程：Caddy 443 直连撞上路由器、ACME 超时实证，改走 Cloudflare Tunnel 一次打通，再用多 Key 给每个使用者单独限模型、限额，主备链路实测对比定下一主一备。
summary: 实战复盘
cover: /img/posts/magpie-gongwang/cover.webp
why: 已发《内网 AI 网关部署实战》的续篇，不重复内网部署，专写「内网网关如何安全暴露到公网」：直连失败的排查实证、Tunnel 选型理由、多 Key 隔离设计、客户端接入填法、主备链路实测对比。
---

家里的网关跑得好好的，内网几台机器都能调，唯独手机够不着——手机上的 AI 助手 App 只认公网地址。想把它接进来，有两条路：路由器上做端口转发，或者让网关主动向外打一条隧道。我两条都试了，第一条撞上路由器，第二条一次打通；顺带还把「一把 key 谁都能用」改成了「每人一把 key，各自限模型、限额」。这篇就是这半天的完整记录：失败的实证、打通的步骤、测速的数字。

## 为什么做这个

我的模型调用原本只在内网跑：网关聚合了好几家供应商，云端虚拟机、另一台机器都能调，一个地址、一套凭证就够了。但手机上的 AI 助手 App 要接进来时卡住了——它只认 OpenAI 兼容的公网端点，内网地址在外面根本不可达。

目标很明确：给网关一个公网入口，让手机能用；同时 key 不能裸奔——以后给别人用，要能按人限模型、按周限额，用完能收回。约束也很现实：路由器暂时动不了，端口转发做不了；云端虚拟机的出口 IP 被 Cloudflare 的验证标记，登不上 Cloudflare 控制台；证书要能正常签发，不能长期顶着自签证书过日子。

上一篇文章讲的是网关怎么在内网立起来，这篇是续篇，只讲它怎么安全地走到公网。

## 工具环境

| 工具/服务 | 用途 | 版本/说明 |
|---|---|---|
| Magpie | 模型聚合网关 | 0.1.2437，监听 0.0.0.0:3425 |
| Caddy | 反向代理 + TLS + 鉴权 | 内网入口 :8443；直连块 :443 待启用 |
| cloudflared | Cloudflare Tunnel 客户端 | 2026.10.7，常驻服务 |
| 域名 | 公网入口域名 | 免费域名，DNS 在 Cloudflare |
| 手机 AI 助手 App | 调用方 | OpenAI 兼容端点 |
| curl | 验证与测速 | 公网实测、主备链路对比 |

## 怎么做的

### 第一步：先走直连——Caddy 443

直连是最直观的路线：域名解析到家里公网 IP，Caddy 在 443 端口接请求、做鉴权、反代网关。先把能做的做完：

1. 在域名注册商的 DNS 控制台加 A 记录，子域名指向家里公网 IP（`203.0.113.10`，占位写法），仅 DNS、不开代理。
2. 改 Caddy 配置前先备份，备份名带日期。新增 `:443` 块，Bearer 鉴权通过后反代网关，不通过返回 401：

```caddy
gateway.example.com:443 {
    # Bearer 鉴权（与内网入口同一凭证），不通过返回 401
    reverse_proxy 192.168.x.68:3425
}
```

新块必须写显式端口 `:443`，不要依赖全局的 `https_port`——我第一版没写，吃了亏，见后面的坑。

3. `:443` 是特权端口，普通用户服务默认绑不上，一次性授权：

```bash
sudo setcap cap_net_bind_service=+ep <Caddy 二进制路径>/caddy
```

4. 重启 Caddy，确认服务 active、`:443` 有监听。本机验证：无凭证请求返回 401，带凭证返回 200，`/v1/models` 返回 204 个模型。走到这一步，直连看起来已经通了。

然后证书签发卡住了。Let's Encrypt 的日志写得明明白白：ACME HTTP-01 验证 `Fetching http://gateway.example.com/.well-known/acme-challenge/...: Timeout during connect (likely firewall problem)`——外网 80 端口到不了网关主机，Caddy 访问日志里零外网请求。根因是路由器没做端口转发。需要的两条转发是：外网 80 → 网关主机:18080（Caddy 的 HTTP 端口，供 ACME 验证），外网 443 → 网关主机:443。

我暂时动不了路由器，直连路线就此挂起：`:443` 块已就绪、监听正常，但当前提供的是自签证书，浏览器直连会报不可信；等转发补齐，Let's Encrypt 会自动签发，再端到端复测。直连没白做——它留下了完整的失败实证，也让我确认了一件事：这条路线的阻塞点不在网关、不在 Caddy，在路由器。

### 第二步：改走 Cloudflare Tunnel

直连走不通，就换思路：不让外网连进来，让网关主机主动向外连出去。Cloudflare Tunnel 就是这个原理——主机上的 cloudflared 主动出站连 Cloudflare 边缘，域名 CNAME 指隧道，不需要端口转发，不需要动路由器，域名又已经在 Cloudflare 上。

1. 下载 cloudflared。GitHub 直连极慢（6MB 下了 4 分钟），改走多源下载脚本：镜像站优先、GitHub 直连回退，官方 SHA256 校验跳过（该 release 无 sha256 文件，以 `cloudflared version` 核对 2026.10.7 为准），镜像站 22 秒下完 40MB。装好后核对版本：

```bash
cloudflared version
```

应显示 2026.10.7。

2. 登录。后台跑起来，日志记到文件，打开输出里的授权链接，在手机上完成授权——云端虚拟机登不上 Cloudflare 控制台，授权这一步只能走手机端：

```bash
nohup cloudflared tunnel login > <日志文件> 2>&1 &
```

3. 建隧道：

```bash
cloudflared tunnel create magpie
```

记下返回的隧道 ID，凭证落在 cloudflared 的凭证目录里。

4. DNS。把子域名指给隧道：

```bash
cloudflared tunnel route dns --overwrite-dns magpie gateway.example.com
```

`--overwrite-dns` 不可省——之前加过 A 记录，不加会报 A 记录已存在（1003）；执行后原 A 记录改为 CNAME 指向隧道。

5. 写配置。核心是一条 ingress 映射，直指网关，不经过 Caddy：

```yaml
ingress:
  - hostname: gateway.example.com
    service: http://192.168.x.68:3425
```

不经过 Caddy 是有意的：手机 App 的单 key 配置只能发一个 Bearer，gateway key 走 Bearer 最顺；网关 key 层本身就是鉴权加限模型加限额，不需要再叠一层 Caddy 鉴权。

6. 服务常驻。写一个用户级 systemd 服务，`enable` 加 `active`，`Restart=always`，断了自己重连。

7. 公网验证。云端虚拟机经出口代理就能测：

```bash
curl -sk https://gateway.example.com/v1/models  # 无 key 应返回 401

curl -sk -H "Authorization: Bearer <gateway key>" https://gateway.example.com/v1/models  # 带 gateway key 应返回 200，204 个模型

curl -sk -H "Authorization: Bearer <gateway key>" -H "Content-Type: application/json" \
  -d '{"model":"bailing/Ling-3.0-flash","messages":[{"role":"user","content":"你好"}],"max_tokens":50}' \
  https://gateway.example.com/v1/chat/completions  # 聊天应返回 200 真实回复
```

三条全过：无 key 是 401（网关原文：no API key was sent），带 key 是 200、204 个模型，聊天返回 200 真实模型回复。至此子域名公网连通，当前唯一公网入口就是 `https://gateway.example.com/v1`。

### 第三步：多 Key 隔离——一把 key 只给一个人、只够一种用途

公网入口打通的同一天，我还做了另一件事：启用多 Key。入口一旦公开，「一把 key 谁都能用」就是隐患——别人拿着我的 key 能调所有模型、烧掉所有额度，收不回来。Magpie 原生支持多 gateway key，官方文档里写得清楚：每 key 可限模型（指定模型、通配、路由组）、限额（按天/周/月，token 数或成本，超限返回 429）、签发短期 key（有效期 1 分钟到 30 天）、只读 key（仅查询用量与模型列表，不可调模型），用量按 key 独立计量。

但启用之前有个坑要先定位：反代指回环地址时，网关会把请求当成本机请求，key 校验直接失效。也就是说，Caddy 上游如果还指着 `127.0.0.1:3425`，key 限制根本不生效。这个定位是实测出来的——启用前经 Caddy 的请求不受 key 限制，而回环直连免 key 正常就是佐证。

启用改动（一次性，重装或迁移时照此重做）：

1. 新增网关服务的 systemd drop-in，设环境变量：

```ini
[Service]
Environment=MAGPIE_ADDR=0.0.0.0:3425
```

选 `0.0.0.0` 而不用内网 IP，是为了既触发远端 key 校验，又保留 `127.0.0.1:3425` 本机免 key 调用——运维直调不受影响。

2. Caddy 配置里两处上游由回环地址改为内网地址（`:8443` 块与 `:443` 块），改前先备份。
3. 重载并重启网关与 Caddy，核对两服务 active，网关监听 `*:3425`。
4. 验证本机免 key 调用仍通：回环直连应返回 200。

然后建 key、限模型、限额，全部走网关自带的管理命令行：

```bash
magpie-cli gateway-key add "<名字>"  # 建 key，名字按用途或持有人起，如 owner、mika

magpie-cli gateway-key list  # 查现有 key

magpie-cli gateway-key models <id> <供应商>/<模型名>  # 限模型：可指定单个模型，也可指定路由组

magpie-cli gateway-key limit <id> add week --tokens <数量>  # 限额：周期可选天/周/月，按 token 数或成本计

magpie-cli gateway-key issue --ttl 1h  # 短期 key：有效期 1 分钟到 30 天，适合临时发给他人试用，到期自动失效

magpie-cli gateway-key add "<名字>" --read-only  # 只读 key：建 key 时直接指定
```

key 值当场保存到本地专用文件（0600），不要只记在聊天里；给他人发 key 走附件或短期 key。

建完 key，我用一把测试 key（限定仅 `bailing/Ling-3.0-flash`、限额每周 1 token）跑了一遍实测矩阵，9 项全过：

| # | 场景 | 预期 | 实测 |
|---|---|---|---|
| 1 | 仅 Caddy 凭证，无 gateway key | 401 | 401（网关：非已启用的 gateway key） |
| 2 | 无任何鉴权 | 401 | 401（Caddy 层拦截） |
| 3 | 双头齐全，GET /v1/models | 200，模型列表按授权过滤 | 200，仅返回 1 个模型（原来 204 个） |
| 4 | key 调未授权模型 | 403 | 403 permission_error（含可用模型列表） |
| 5 | key 调授权模型 | 200 真实回复 | 200 |
| 6 | 限额 key 第 1 次调用 | 200 | 200 |
| 7 | 同 key 第 2 次调用 | 429 | 429（含重置时间） |
| 8 | 限额 key 耗尽后另一 key 调用 | 200（用量隔离） | 200 |
| 9 | 回环直连 127.0.0.1:3425 | 200（本机免 key） | 200 |

第 3 行最值得留意：`/v1/models` 返回的模型数等于该 key 的授权范围，不是网关模型总数——看到只剩 1 个模型，先查 key 的授权，不要当成网关故障。第 8 行验证了用量隔离：一个 key 耗尽不影响其他 key。

鉴权拦截实测（无 key 与错 key 都返回 401，只有正确 key 才能拿到 200）：

![](/img/posts/magpie-gongwang/magpie-gongwang-02-auth.png)

收尾：测试 key 全部删除，查 key 列表为空。另建了一把 owner key（模型不限），只给管理员或协调者全量调用，不直接发给普通使用者。新开 key 给他人时，优先用「限模型 + 限额 + 短期 key」组合。

### 第四步：客户端接入（以手机 App 为例）

入口和 key 都有了，手机 App 的填法很简单：

- Base URL：`https://gateway.example.com/v1`
- API Key：填发给该使用者的 gateway key（走 Bearer）
- 模型名：带网关前缀，如 `bailing/Ling-3.0-flash`；也可以填路由组名，由网关按顺序选模型

这里有个成本细节值得单独讲。手机 App 一次任务约 2–3 万 token，原来的两个手动路由组里混有付费模型，不适合长期烧。我新建了一个专用免费路由 `group/mika-free`，路由顺序按费率从低到高排，六项实测（工具调用加看图）后定了 v2 版顺序：

1. Atria-Dawn（0 墨点，双号）
2. Atria-Dawn（0 墨点，另一号）
3. qwen3.8-27b（800/2700，双号）
4. qwen3.8-27b（800/2700，另一号）
5. kimi-k2.6（6500/27000，仅小号，能力兜底）
6. doubao-seed-evolving（每模型 50 万 token 免费，换供应商兜底）

实测结论：工具调用 14 个模型全部通过；看图通过的是 Atria-Dawn、qwen3.8-27b（双号）和 kimi-k2.6（仅小号，主号看图两轮失败，疑账号侧波动）；仅工具可用、看图断流的是 intern-s2、Agents-A1、Sage-A1.5、deepseek-v4.1-flash-1017。移出路由的是最贵的两档（glm-5.3，8000/28000）、看图不稳的 kimi-k2.6 主号、以及没验过看图的 Ling-3.0-flash。同样 2–3 万 token 的任务，新顺序前四名是 0 到 800/2700，成本约原来的 1/8 到 0。

验证：经公网调 `group/mika-free` 返回 200，实际走 Atria-Dawn，回复「你好」正常。手机 App 里主模型、看图模型、轻量模型三处都可以填 `group/mika-free`；也可以主模型填路由组、轻量模型单独填 `bailing/Ling-3.0-flash`，更快更省。

两条路线的填法对照：

| 接法 | 主备 | 入口 | 请求头 |
|---|---|---|---|
| 经 Tunnel | 主 | `https://gateway.example.com/v1` | `Authorization: Bearer <gateway key>`（只需一个 Bearer） |
| 经 Caddy | 备 | 本地备用隧道端口或直连 `:443`（待路由器转发，当前挂起） | `Authorization: Bearer <Caddy 凭证>` + `x-api-key: <gateway key>`（两个头缺一不可） |

经备用隧道 curl 还要同时满足两点：加 `--http1.1`，加 `-H "Host: 192.168.x.68:8443"`——Caddy 按 Host 路由，缺了这个头会返回空 200。

```bash
curl -sk -H "Authorization: Bearer <gateway key>" https://gateway.example.com/v1/models  # 经 Tunnel（公网）：只需 gateway key

curl -sk --http1.1 -H "Host: 192.168.x.68:8443" \
  -H "Authorization: Bearer <Caddy 凭证>" \
  -H "x-api-key: <gateway key>" \
  https://127.0.0.1:18443/v1/models  # 经 Caddy（备用隧道）：双头 + Host 头
```

### 第五步：主备链路测速，定一主一备

两条路都通了，最后定策略：日常走哪条、故障切哪条。方法很直接：`GET /v1/models` 各测 3 次，记首字节与总计时间。

| 路线 | 首字节（3 次） | 总计（3 次） | 平均总计 |
|---|---|---|---|
| 子域名（Cloudflare Tunnel） | 1.22 / 1.14 / 0.91s | 1.59 / 1.51 / 1.59s | 约 1.56s |
| 备用隧道（经内网中转 → Caddy :8443） | 1.28 / 1.75 / 1.28s | 2.14 / 2.55 / 2.02s | 约 2.24s |

子域名快约 0.7 秒/次，原因是少两级隧道转发。结论：主 = 子域名公网入口，备 = 备用隧道；子域名或 Cloudflare 故障时切备链路。日常调用优先走主链路，备用隧道按需建连、用完即断，不长期挂着；cloudflared 的出站隧道是常驻服务，不断连。

公网入口实测（模型清单随网关配置变化，截图时为 195 个）：

![](/img/posts/magpie-gongwang/magpie-gongwang-01-models.png)

## 踩过的坑

### 坑 1：Caddy 新块抢了 8443 端口，重启循环

现象：Caddy 配置改完 `:443` 块，一重启就循环起不来。

原因：全局 `https_port 8443` 让新块也想绑 8443，跟本机上已占 `127.0.0.1:8443` 的中转服务冲突。

解法：新块写显式端口 `:443`，不依赖全局 `https_port`。改完重启一次就起来了。

### 坑 2：绑 443 报 permission denied

现象：`:443` 块写好了，Caddy 启动报 permission denied。

原因：`:443` 是特权端口（小于 1024），普通用户服务默认绑不上。

解法：`sudo setcap cap_net_bind_service=+ep <Caddy 二进制路径>/caddy`，一次性授权，之后就能正常绑 443。

### 坑 3：证书签不下来，ACME HTTP-01 超时

现象：Let's Encrypt 签证书失败，Caddy 日志里 ACME 验证超时。

原因：外网 80 端口到不了网关主机，路由器没做端口转发；Caddy 访问日志里零外网请求——请求根本没进来，不是证书配置写错了。

解法：短期绕行 Tunnel（已通）；长期等路由器转发补齐（外网 80 → 网关主机:18080、外网 443 → 网关主机:443），转发通后 Let's Encrypt 自动签发。这个坑的教训是：证书失败先看访问日志有没有外网请求，没有请求就是网络没通，别在证书配置上打转。

### 坑 4：经反代带 key 也放行，key 限制不生效

现象：多 Key 启用前，经 Caddy 的请求带了 key，key 限制却不生效。

原因：Caddy 反代到 `127.0.0.1:3425` 时对端是回环地址，网关把请求视为本机请求，直接忽略 key。

解法：网关服务加 systemd drop-in，设 `MAGPIE_ADDR=0.0.0.0:3425`；Caddy 两处上游由回环地址改为内网地址；重启两服务，网关监听 `*:3425`。选 `0.0.0.0` 而不用内网 IP，是为了既触发远端 key 校验，又保留 `127.0.0.1:3425` 本机免 key 调用。改完验证：仅带 Caddy 凭证、不带 gateway key 时返回 401，说明校验生效了。

### 坑 5：只带一层凭证调模型 401

现象：多 Key 启用后，只带 Caddy 凭证调模型，返回 401。

原因：启用多 Key 后经 Caddy 必须双头——`Authorization: Bearer <Caddy 凭证>` 加 `x-api-key: <gateway key>`，缺一个就 401。

解法：两个头同时带。排错时先确认走的是哪条路线：经 Tunnel 只需 gateway key 一个 Bearer，经 Caddy 必须双头，两条路线的填法不一样，照错了就 401。

### 坑 6：备用隧道 curl 返回空 200

现象：经备用隧道 curl，返回空 200，什么都没有。

原因：没带 Host 头，Caddy 按 Host 路由，站点不匹配就不处理。

解法：curl 加 `-H "Host: 192.168.x.68:8443"`，再加 `--http1.1`。写进常用命令里就不会漏。

### 坑 7：route dns 报 A 记录已存在

现象：`cloudflared tunnel route dns` 报 A 记录已存在（1003）。

原因：之前在手机端已经加过 A 记录。

解法：加 `--overwrite-dns`，执行后原 A 记录改为 CNAME 指向隧道。这是预期行为，不是故障；恢复直连时再把 DNS 改回 A 记录。

### 坑 8：云端虚拟机上登不上 Cloudflare

现象：云端虚拟机上 Cloudflare 邮箱密码登录与 GitHub OAuth 登录都被拦，验证失败。

原因：虚拟机出口 IP 被 Cloudflare 的验证标记。

解法：不在虚拟机上重试，DNS 添加、授权确认一律走手机端。换浏览器、换会话都修不了，这是出口 IP 的问题。

### 坑 9：cloudflared 下载下来是坏的

现象：下载好的 cloudflared 二进制损坏或版本不对。

原因：旧的慢速下载进程在杀掉本地会话后仍在网关主机后台跑，与新下载写同一个文件，两个进程互相覆盖。

解法：上网关主机杀掉残留下载进程，重新下载后以 `cloudflared version` 核对版本号（2026.10.7）确认文件完好。下载大文件时，先确认没有残留进程在写同一个文件。

### 坑 10：测速第一次 400，凭证文件别整段塞进请求头

现象：主备链路测速时备用隧道第一次测出 400。

原因：测试写法错了——保存凭证的文件里除了 key 还有说明文字，直接整段拼进 `Authorization` 头，请求头就脏了。

解法：只抽出 64 位十六进制 key 再用（`grep -oE '[0-9a-f]{64}' 凭证文件`），别整段拼。测速数字以修正后的三次为准。

## 注意事项

- 两套凭证别混：经 Caddy 双头，经 Tunnel 单 Bearer；排错时先确认走的是哪条路线、带了几个头。
- DNS 是 CNAME 还是 A 记录，取决于当前走哪条路线；切路线前先改 DNS，别两边打架。
- 429 是限额耗尽，等窗口重置，别硬刷；限额 key 的 429 响应里含重置时间。
- `/v1/models` 返回数等于该 key 的授权范围，不是网关模型总数；看到只剩 1 个模型，先查 key 的授权。
- 403 先看报错里的可用模型列表，多数情况是 key 没授权该模型，补授权即可，不是 key 失效。
- 测试 key 用完即删；正式 key 按人或用途命名，名字写清楚。
- 本机免 key 通道只留在网关主机上运维用，别当对外入口，也别把它写成公开地址。
- 改 Caddy 配置前必备份，备份名带日期；改完先看服务状态，再测接口。
- 直连块当前是自签证书，浏览器直连会报不可信；转发补齐、证书签下来就恢复正常。
- 凭证只存本地专用文件（0600），建 key 当场落盘，不贴聊天、不进文档、不进仓库；发给他人走附件或短期 key。
- 备用隧道按需建连、用完即断；cloudflared 的出站隧道是常驻服务，不断连，不要停它。
- 端口转发不要指错目标：外网 80 指网关主机:18080（供 ACME 验证），外网 443 指网关主机:443；不要直接指 3425，网关端口不对公网开放。

## 复盘

做对的三件事：

第一，先直连后绕行。直连失败没有白费——它留下了 ACME 超时的日志实证，让我确认阻塞点在路由器不在网关；也正因为直连的配置先做好了，转发补齐那天不用再返工，直接复测就行。

第二，鉴权分层。网关层管「谁能用什么」（key 限模型、限额），接入层管「谁能进来」（Caddy Bearer、Tunnel 单 Bearer），两层各管各的。后来排错时，401 先看少了哪个头、403 先看 key 的授权，定位都是顺着分层走的，没走过弯路。

第三，实测矩阵先行。多 Key 不是配完就算完，9 项矩阵跑完才算启用；限额 key 第二次调用才 429、用量隔离换 key 仍 200，这些行为都是跑出来的，不是看文档猜的。测试 key 用完即删，正式 key 才干净。

给后来人三条建议：内网服务要出公网，先确认路由器动不动得了，动不了就别在直连上死磕，主动出站的隧道是更稳的路；反代指回环地址时留个心眼，网关可能把请求当成本机请求、直接跳过 key 校验；最后，入口公开之前先把 key 的隔离做完，限模型、限额、短期 key 三件套配齐再给人用，别等 key 泄露了再补。

## 总结

- 内网服务要出公网，先确认路由器动不动得了，动不了就别在直连上死磕，主动出站的隧道是更稳的路。
- 鉴权要分层：网关层管「谁能用什么」，接入层管「谁能进来」，两层各管各的，出问题才定位得快。
- 回环地址是隐形坑：反代指回环时网关会把请求当成本机请求，key 校验直接失效，改监听地址才能让校验生效。
- 数字要自己测：主备链路快 0.7 秒、限额第二次调用才 429，这些结论都是跑出来的，不是看文档猜的。

---

以上，全文完。

最后认识一下，我是 Liyu，一名 AI 实践爱好者，会不定期记录我的学习过程，期待你的关注和分享。
