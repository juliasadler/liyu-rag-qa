---
title: 内网 AI 网关部署实战：magpie 聚合多供应商
date: 2026-11-01 10:42
desc: magpie 9 月底发布、17 天涨了 8000 star，但网上的教程几乎都在讲本机怎么用。这篇记录我把 magpie 部署到内网主机的全过程：隧道建连、systemd 持久化、TLS+Bearer 封装、12 家供应商接入，云端 VM 和 Kali 多端一次调通。
summary: 实战复盘
cover: /img/posts/magpie-gateway/cover.webp
why: 网上的 magpie 教程都在讲本机使用，这篇专写内网服务器部署线：隧道建连、TLS+Bearer 安全封装、多端接入验证，部署步骤和排错表可直接复用。
---

手里攒了一堆大模型 API——免费的、限免的、按量计费的，分散在五六个渠道里，每次换模型都要改 key、改地址、改参数。magpie 9 月底发布，17 天涨了 8000 star，主打的就是"一个网关聚合所有供应商"。但网上的教程几乎都在讲本机怎么用，没人讲怎么把它搬进内网服务器、怎么给裸 HTTP 接口加上 TLS 和鉴权、怎么让云端和另一台机器都调得通。这篇记录我把 magpie 部署到内网主机的全过程：6 个阶段，从隧道建连、systemd 持久化、TLS+Bearer 封装，到 12 家供应商接入和路由优化，踩的坑都留下了。

## 为什么做这个

我的模型调用分散在四个地方：云端 VM、Kali 虚拟机、本地笔记本，还有偶尔用的手机。每个地方都要配一遍 key，换模型就得到处改。更麻烦的是有些渠道只给内网机器用，云端直连调不通。

magpie 的定位正好对上这个痛点：OpenAI 兼容的网关，`magpie provider add` 一行命令接一个供应商，调用时只换 `model` 字段里的 `供应商/模型名`，key 和地址都不用动。但默认的 `magpie serve` 只监听 localhost、裸 HTTP、无鉴权——放在内网服务器上给多台机器用，这三样都得自己补。

所以目标很明确：在内网主机上立一个长期运行的 magpie 网关，对外只暴露一个 HTTPS 接口（TLS+Bearer），后面挂 12 家供应商；云端 VM 和 Kali 都能调；VM 替换、主机重启都不怕。

## 工具环境

| 工具 | 用途 | 版本/说明 |
|---|---|---|
| magpie-cli（静态二进制） | 网关本体，只监听 127.0.0.1:3425 | v0.1.1279 |
| magpie（图形版） | 桌面端管理界面，与网关共存 | v0.1.1279 |
| Caddy | TLS 终止 + Bearer 鉴权，反代到 3425 | v2.11.7 |
| mkcert | 签发含 IP SAN 的自签证书 | v1.4.4 |
| systemd（user 级） | 网关/Caddy/代理开机自启与崩溃自拉 | Linger=yes |
| wstunnel | 云端 VM ↔ 内网主机的 SSH 端口转发 | 纯 TCP |
| magpie-call.sh | Kali 侧快捷调用脚本（含本地缓存） | 自研 |

最终架构：

```
调用方（Kali / 云端 VM / 内网其他机器）
  → https://<网关内网IP>:8443/v1（Caddy：TLS + Bearer 鉴权）
  → http://127.0.0.1:3425（magpie 网关，只监听 localhost）
  → 12 家供应商（直连外网 API / 经 7897 代理 / 本地后端）
```

## 怎么做的

### 阶段一：隧道建连与环境侦察

云端 VM 到内网没有直连路由，走 wstunnel 做的 SSH 端口转发。隧道通了之后先做环境侦察：确认主机名、用户、系统版本，检查 3425、7897 等端口的占用情况。

这一步顺手摸清了内网主机的网络能力：外网 API 直连可用（DeepSeek 返回 401 说明网络通、只是缺 key），DNS 正常；本地 7897 代理端口在听，后面 Google 系的模型要靠它。

### 阶段二：传二进制与部署网关

magpie-cli 是 50MB 左右的静态二进制。经隧道传大文件是第一个坎：单 `cat | ssh` 传到 78 秒被远端关闭；改分片逐传又遇到隧道对持续数据流极慢。最后走的路是让内网主机直连外网，从镜像站下载官方 release，再用官方公布的 sha256 校验——第三方镜像 + 官方哈希兜底，可信度不受影响，50MB 约 4 分钟下完。

部署本身一次成功：二进制放 `~/magpie/`，写一个 systemd user 级 unit（`magpie-gateway.service`，`Restart=always`，`loginctl Linger=yes` 保证注销后自启），`systemctl --user enable/start` 后 `curl http://127.0.0.1:3425/v1/models` 返回空列表——符合预期（还没接供应商）。

选型上没用 tmux：systemd user 服务开机自启、崩溃自拉，比 tmux 稳。

### 阶段三：TLS + Bearer 封装

`magpie serve` 原生其实支持 `--tls-cert/--tls-key`，但我要的是一层统一的鉴权，所以选了 Caddy 做反向代理：

1. `mkcert -install`（用户级），签发含 IP SAN 的证书：`mkcert <网关内网IP> localhost 127.0.0.1`
2. `openssl rand -hex 32` 生成 Bearer token，存本地 600 权限文件，不进任何聊天记录和文档
3. Caddyfile（敏感值已占位）：监听 `https://<网关内网IP>:8443`，`@auth` 匹配 Bearer 头后反代到 127.0.0.1:3425，未命中返回 401。注意 `header_up -X-Forwarded-*` 三行是必备的（见坑 3）：

```
https://<网关内网IP>:8443 {
    tls <证书.pem> <证书-key.pem>

    @auth header Authorization "Bearer <BEARER_TOKEN>"
    handle @auth {
        reverse_proxy 127.0.0.1:3425 {
            header_up -X-Forwarded-For
            header_up -X-Forwarded-Proto
            header_up -X-Forwarded-Host
        }
    }
    handle {
        respond "Unauthorized" 401
    }
}
```

systemd unit（`~/.config/systemd/user/magpie-gateway.service`，敏感路径已占位）：

```ini
[Unit]
Description=magpie gateway
After=network-online.target

[Service]
ExecStart=<HOME>/magpie/magpie-cli serve
Restart=always
RestartSec=5

[Install]
WantedBy=default.target
```

`loginctl enable-linger` 保证注销后自启；Caddy 的 unit 同理（`caddy-magpie.service`，`ExecStart` 指向 caddy 二进制 + Caddyfile）。

4. Caddy 自己也做成 systemd user 服务（`caddy-magpie.service`）

验证三步：好 token 返回模型列表 JSON；错 token 401；无 token 401。

### 阶段四：供应商批量接入

关键认知：**供应商必须用 `magpie provider add` CLI 添加**，手动改 `providers.json` 会被桌面版 magpie 回写覆盖——这是第一天就用教训换来的。

接入分三批。第一批：把本地已有的 3 家 key 经管道同步过去（`cat providers.json | ssh` 直写，key 不落地聊天）——unisound 是外网 API，一次跑通；wb2api 和 mistral-web2api 的配置指向 `127.0.0.1` 的本地后端服务，那是云端 VM 本地的地址，在内网主机上对应服务不存在，模型列表为空（见坑 4）。wb2api 是后来把 WorkBuddy 后端迁到内网主机上才跑通的，并非一次成功。

第二批：用 CLI 逐家添加百灵、agnes、端砚双号等：`magpie provider add <name> url=<url> key='<key>'`，CLI 会自动拉取模型列表。12 家供应商最终 6 家全通、4 家 key 有效但受限（余额不足/模型下架/session 过期）、2 家要用户处理（无权限/账号余额为零）。

每家接入后都做真实调用冒烟：经网关调一个最小 prompt，返回 200 才算数。

网关聚合效果实测（单接口拉出全部模型）：

![](/img/posts/magpie-gateway/magpie-gateway-02-models.png)

### 阶段五：多端接入验证

- **Kali**：经 `https://<网关内网IP>:8443` + CA 证书 + Bearer，模型列表、鉴权失败 401、真实调用 200，全链路通过。配了 `magpie-call.sh` 快捷脚本。
- **云端 VM**：经 SSH 隧道把远端 8443 转发到本地 18443，再 curl 调用。注意两个坑：curl 默认协商 HTTP/2 时 Caddy 回空 200，必须 `--http1.1`；还要带 `Host: <网关内网IP>:8443` 头。

云端 VM 侧一键建连实测：

![](/img/posts/magpie-gateway/magpie-gateway-01-tunnel.png)

经隧道调网关的一次真实调用：

![](/img/posts/magpie-gateway/magpie-gateway-03-call.png)

### 阶段六：路由优化与长期机制

网关跑起来后做了三层优化：

1. **fallback 链**：`magpie provider fallback <name> <m1> <m2>`，主供应商 429/超时自动切备用。`smart` 路由只看配额不处理故障，fallback 补齐故障切换。
2. **意图路由兜底**：长请求（token 数大）直接走最便宜的模型，不经分类器，省几百毫秒。
3. **客户端缓存**：`magpie-call.sh` 加 md5 缓存（TTL 24h），prompt 先归一化（转小写、去首尾空白、压缩连续空白）再算 key，命中率明显提升，二次命中 0.04 秒。

长期机制：以后有新的免费/限免模型就同步到这个网关；所有调用统一走网关入口；云端 VM 上的 magpie 降为备用。

## 踩过的坑

**坑 1：把 VM 替换误判成隧道崩溃。** 传二进制时隧道两次"死亡"，查了半天，结果是云端 VM 在那一分钟被整体替换了（uptime 只剩 1 分钟、/tmp 被清空），隧道进程是被连带杀掉的。教训三条：/tmp 不可靠，辅助脚本一律放持久目录；隧道是易失的，每阶段动手前先检查端口存活；大文件传输必须幂等，支持断点续传。

**坑 2：手改 providers.json 被覆盖。** 桌面版 magpie 在运行时会回写 providers.json，手改的配置重启就丢。必须用 `magpie provider add/set` CLI 操作。

**坑 3：Caddy 默认加的 X-Forwarded-For 被 magpie 拒绝。** magpie 检测到代理头直接拒绝请求（"came through a proxy or tunnel"）。解法是在 `reverse_proxy` 里把 `X-Forwarded-For`、`X-Forwarded-Proto`、`X-Forwarded-Host` 全去掉。

**坑 4：127.0.0.1 的供应商后端在异机上不可用。** 有两家供应商的配置指向 `127.0.0.1` 的本地后端服务——那是云端 VM 本地的地址，同步到内网主机后指向了内网主机的 localhost，那边没跑对应服务，模型列表为空。localhost 后端不能跟着配置文件一起搬家。

**坑 5：curl HTTP/2 下 Caddy 回空 200。** TLS 握手正常、状态码 200，但 body 是空的。必须 `--http1.1` + `Host` 头。

**坑 6：Bearer 和 Web 管理页 key 混淆。** 网关 API 鉴权用的 64 位 hex Bearer，和 Web 管理页（:7788）的 key 是两套，拿错就 401。

**坑 7：`--gateway`  flag 和已有鉴权架构冲突。** 试过用 `magpie web --gateway` 合并网关和 Web UI，结果 Web 的鉴权拦截了 API 请求。回退为分离架构：网关走 Caddy Bearer，Web UI 走 URL key。

**坑 8：SSH 频率触发服务端速率限制。** 内网主机的 sshd 有速率限制，短时间多次 SSH 会被临时封禁约 30 秒。批量命令合并成一次 SSH 发过去。

## 注意事项

- **key 管理**：所有 key 存 600 权限的本地 env 文件，同步走管道，绝不进聊天记录、日志和文档。这是铁律。
- **隧道策略**：按需建连、用完即断。隧道客户端不常驻，密码走 askpass 自动填充，不打扰人。
- **端口规划**：3425 给 magpie 网关，8443 给 Caddy TLS 入口，7788/7789 给 Web 管理页，互不冲突，事先想好。
- **代理依赖**：部分供应商（Google 系等）要走 7897 代理。主机重启后 GUI 可能没起来，配一个独立的 mihomo systemd 服务做双保险，不依赖桌面登录。
- **证书分发**：自签 CA 要拷到每个调用端（Kali、云端 VM），调用时 `--cacert` 指定，内网可信环境也可以跳过验证。

## 长期维护

- systemd user 服务 + `Linger=yes`：magpie 网关、Caddy、mihomo 代理全部开机自启，注销不掉线。
- 新供应商接入：`magpie provider add` 一行命令，加完做真实调用冒烟，更新文档里的模型列表。
- 排错速查表：按"症状 → 原因 → 解法"维护，出一次坑记一条，下次 30 秒定位。
- 监控：定期经网关跑一遍全量模型可用性检测（最小 prompt、短超时），限流/余额问题早发现。

## 复盘

这次部署最值钱的不是"装上了"，而是前面四个坑：VM 替换误判、providers.json 被覆盖、X-Forwarded-For 被拒、localhost 后端搬家失效——每一个都是"在本机跑得好好的，一上内网就翻车"的典型。共性是：**本机和服务器是两种环境，任何"本机理所当然"的东西（/tmp 可用、localhost 可达、配置文件随便改）到服务器上都要重新验证。**

选型上也有两次"差点走弯路"：tmux vs systemd（选了 systemd，省掉了会话管理的全部心智负担）、原生 TLS vs Caddy（选了 Caddy，因为鉴权层迟早要加，不如一次到位）。

如果重来一次，我会先做三件事：先摸清主机的网络出口能力（决定下载源和代理方案），先定端口规划（避免 3425/8443/7788 打架），先把 key 管理流程定死（管道同步、不落地）。这三件定了，后面几个阶段至少一半不会返工。

## 总结

- 内网 AI 网关的核心是三层：magpie 做供应商聚合（只听 localhost）、Caddy 做 TLS 终止和 Bearer 鉴权、systemd 做持久化。
- 供应商一律用 `magpie provider add` CLI 接入，手改 providers.json 会被桌面版覆盖。
- 大文件进内网走"主机直下镜像 + 官方哈希校验"，比经隧道传可靠一个数量级。
- 多端调用的关键是把鉴权和证书链路走通：Kali 用 CA+Bearer 直调，云端 VM 经 SSH 隧道转发（记得 `--http1.1`）。
- 排错按"症状 → 原因 → 解法"记表，长期维护靠 systemd 自启 + 定期全量检测。

---

以上，全文完。

最后认识一下，我是 Liyu，一名 AI 实践爱好者，会不定期记录我的学习过程，期待你的关注和分享。
