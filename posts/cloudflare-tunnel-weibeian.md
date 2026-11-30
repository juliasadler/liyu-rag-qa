---
title: 未备案域名 + 大陆服务器：Caddy 拿证五轮失败，改走 Cloudflare Tunnel
date: 2026-11-10
desc: 给华为云主机上的 Uptime Kuma 配不带端口的 HTTPS 域名，Caddy 加 Let's Encrypt 五轮拿证全失败：HTTP 挑战被改向 403、TLS 挑战被 SNI 识别重置。根因是域名未备案加服务器在大陆，入方向 80/443 被网络层拦截；改走 Cloudflare Tunnel 出站建连一次打通，八项验证全过。
summary: 实战复盘
cover: /img/posts/cloudflare-tunnel-weibeian/cover.webp
why: 已发《Magpie 内网网关公网接入实战》的续篇角度对照：那篇是路由器未做端口转发，这篇是域名未备案加服务器在大陆；不重复 Tunnel 通用建连步骤，专写「未备案撞墙的排查链」。
---

我在一台华为云主机上跑着 Uptime Kuma 做服务监控，一直想给它配一个不带端口的 HTTPS 域名，浏览器里直接输域名就能打开面板，而不是尴尬地拖着个 :3001。最初我选了最常规的路线：Caddy 反代加 Let's Encrypt 自动拿证，结果连续五轮申请证书全部失败，一个证都没拿到。把整条链路翻了一遍才确认，问题出在“域名没备案 + 服务器在大陆”这个组合上——入方向的 80/443 在网络层就被拦了，证书验证根本走不通。最后换了个思路，改走 Cloudflare Tunnel，从装 cloudflared 到浏览器里出现小锁，一次打通。这篇文章把排查思路和落地步骤完整记下来，遇到同样组合的朋友可以直接照着做。

> 以下用 `monitor.example.com` 作为示例域名，你换成自己的域名照做就行。

## 为什么做这个

目标很明确：让 `https://monitor.example.com` 反代到这台华为云 Flexus L 主机上的 Uptime Kuma（监听 127.0.0.1:3001），访问时不带端口。

最初方案是教科书式的：

- 主机上装 Caddy，把流量反代到本机的 127.0.0.1:3001，由 Caddy 自动向 Let's Encrypt 申请证书、负责续期；
- Cloudflare 上给 jk 配一条 A 记录指向源站 <源站公网IP>，灰云状态、仅 DNS 解析，不经过 Cloudflare 的代理。

这套方案有个前提：公网能正常访问主机的 80/443 端口，Let's Encrypt 的验证请求要从外网进来。而这台服务器在大陆，域名又没备案，入方向的 80/443 在网络层就被拦了，Caddy 折腾了五轮拿证全部失败，这条路直接判死刑。

> 上一篇《Magpie 内网网关公网接入实战》最后也是靠 Cloudflare Tunnel 收的场，但那篇的失败原因很单纯：家里路由器没做端口转发，外网 80 端口到不了网关主机。这篇完全不是路由器的问题——路由器这一侧根本不存在，是域名未备案加服务器在大陆，入方向 80/443 被网络层拦截。

两篇都用 Cloudflare Tunnel，撞的墙却完全不同。所以本篇不重复 Tunnel 的通用建连步骤，只讲这一条排查链和它自己的坑。

## 工具环境

先把手头的东西列清楚：

| 工具 | 用途 | 版本或说明 |
| --- | --- | --- |
| 华为云 Flexus L 主机 | 源站，跑 Uptime Kuma | Ubuntu 24.04，Uptime Kuma 监听 127.0.0.1:3001 |
| Caddy | 反向代理 + 自动拿证 | 最初的方案，五轮拿证失败后弃用 |
| cloudflared | 建立、维持 Cloudflare Tunnel | 2026.10.7 |
| monitor.example.com | 对外的目标域名 | 示例域名，换成你自己的；本文场景：未备案，DNS 托管在 Cloudflare |
| curl / openssl / sqlite3 | 验证用 | 系统自带，验证阶段使用 |

## 怎么做的

动手之前先把方案原理说透，后面每一步为什么这么做就都顺了。cloudflared 跑在源站上，由源站**出站**主动去连 Cloudflare 的边缘节点，建立一条加密 Tunnel（底层走 QUIC）。访客访问域名时，连的是 Cloudflare 边缘，TLS 在边缘用 Cloudflare 的证书直接终结，流量再经 Tunnel 回到源站的 127.0.0.1:3001。整条链路里，入方向的 80/443 压根没用到，备案拦截自然无从下手；源站也不需要自己拿证书、管续期，这两件麻烦事全交给 Cloudflare 边缘。它和上一篇 Magpie 那条 Tunnel 的区别只在落点：Magpie 的 Tunnel 落在家里内网主机上，jk 这条落在华为云主机上，直连本机 127.0.0.1:3001，中间也不经过 Caddy。

### 步骤 1：装 cloudflared

cloudflared 是 Cloudflare 官方的 Tunnel 客户端，得常驻在源站上替我把 Tunnel 维持住。主机是 Ubuntu 24.04，最省事的装法是直接从[官方 GitHub Releases](https://github.com/cloudflare/cloudflared/releases) 下载 deb 包（amd64 架构），本次用的版本是 2026.10.7：

```bash
wget -O /tmp/cloudflared.deb https://github.com/cloudflare/cloudflared/releases/download/2026.10.7/cloudflared-linux-amd64.deb
dpkg -i /tmp/cloudflared.deb
```

装完必须核对版本，确认下载到的确实是 amd64 的包、版本也没下错：

```bash
cloudflared --version
```

预期输出里能看到 **2026.10.7** 的字样。这一步没有任何花样，就是为后面打地基——先把版本定死，排查时能少一个变量。

### 步骤 2：Cloudflare 账号授权

建 Tunnel 之前，得先让 cloudflared 拿到操作我这个 Cloudflare 账号的授权：

```bash
cloudflared tunnel login
```

执行后终端会打印一个授权链接，复制到浏览器里打开，选中区域 example.com，点授权。成功后页面会提示 Cloudflared 已安装证书。

我的验证方式是直接看证书文件落没落盘：

```bash
ls -l ~/.cloudflared/cert.pem
head -n 1 ~/.cloudflared/cert.pem
```

正常情况下 `~/.cloudflared/cert.pem` 已经出现，大小约 **282 字节**，第一行是 `-----BEGIN ARGO TUNNEL TOKEN-----`，两个条件都对上，授权才算真正完成。

这里有个容易踩的坑：如果浏览器那边迟迟没反应，**不要盲目重跑 login**。每重跑一次，回调 token 都会变，之前那次授权流程就作废了，越跑越乱。正确姿势是先查 cert.pem 在不在，再看 login 进程还活着没，确认真的卡死了再重新来。

### 步骤 3：建 Tunnel

授权到手，接着把 jk 这条 Tunnel 建出来。我先切到 cloudflared 的工作目录再执行创建——凭据文件和后面的配置都会放在这里，集中一处省得到处翻：

```bash
cd ~/.cloudflared
cloudflared tunnel create jk-huawei
```

名字是随手起的，jk-huawei 就是为了提醒自己：这条 Tunnel 落在华为云那台机器上。

预期返回一行 **Created tunnel jk-huawei with id <tunnel-id>**，同时这份 Tunnel 的凭据文件会写到 <凭据文件路径>，也就是 `~/.cloudflared/` 下面以 `<tunnel-id>.json` 命名的那个文件，权限是 **600**。这个文件要妥善保管——源站这一侧能不能连上 Cloudflare，靠的就是它。

### 步骤 4：配 DNS 路由

Tunnel 建好了，还得告诉 Cloudflare：jk 这个主机名的流量以后走这条 Tunnel。一条命令：

```bash
cloudflared tunnel route dns jk-huawei monitor.example.com
```

预期返回：

> Added CNAME monitor.example.com which will route to this tunnel

我这一步第一次就翻车了。之前 Caddy 方案那会儿，Cloudflare 上已经给 jk 配过一条指向 <源站公网IP> 的 A 记录（灰云、仅 DNS），同名主机早被占了位，命令直接报错：

> code: 1003
> An A, AAAA, or CNAME record with that host already exists

解法很简单，带上 `--overwrite-dns` 重跑一遍：

```bash
cloudflared tunnel route dns --overwrite-dns jk-huawei monitor.example.com
```

这次顺利通过。回头到 Cloudflare 控制台确认了一眼：原来那条 A 记录被替换成了指向 Tunnel 的 CNAME，代理状态也自动开成了橙云。最后在源站上验证解析是不是真切过去了：

```bash
getent hosts monitor.example.com
```

输出的 IP 应该落在 Cloudflare 的边缘 IP 段里，**而不是 <源站公网IP>**。如果解析回来的还是源站自己的公网地址，说明 DNS 没切干净，得回去检查那条 A 记录有没有真被替换掉。

### 步骤 5：写 config.yml

Tunnel 的配置文件放在 /root/.cloudflared/config.yml，权限收得很紧，只有 600。内容就几行：

```yaml
tunnel: <tunnel-id>
credentials-file: <凭据文件路径>
ingress:
  - hostname: monitor.example.com
    service: http://127.0.0.1:3001
  - service: http_status:404
```

两个点说一下：

- `ingress` 是按顺序匹配的，第一条把 monitor.example.com 的流量转给本机 3001 端口，Uptime Kuma 就监听在那里；
- 最后一条 `- service: http_status:404` 是兜底规则：所有没匹配到的主机名一律直接返回 404。

写完先校验一遍：

```bash
cloudflared tunnel ingress validate
```

输出 OK，说明文件格式和规则顺序都没问题。

### 步骤 6：跑成 systemd 服务

手动前台跑 cloudflared 只适合调试，长期挂着必须交给 systemd 托管：

```bash
cloudflared service install
systemctl enable cloudflared
systemctl start cloudflared
sleep 5
systemctl is-active cloudflared
systemctl is-enabled cloudflared
journalctl -u cloudflared --no-pager -n 15
```

`is-active` 预期返回 active，`is-enabled` 预期返回 enabled。重点看日志最后几行，预期出现四次注册成功的记录：

> Registered tunnel connection connIndex=0/1/2/3，protocol=quic

也就是到 Cloudflare 边缘建了 4 条 QUIC 连接，全程没有 error。日志里有一条无害警告 `ICMP proxy feature is disabled`，和 ping_group_range 内核参数有关——cloudflared 想代理 ICMP 流量但权限不够。这次只做 HTTP 反代，根本用不到 ICMP，直接忽略。

四条连接全部注册成功，日志长这样：

![](/img/posts/cloudflare-tunnel-weibeian/cloudflare-tunnel-weibeian-02-tunnel-conn.png)

### 步骤 7：停掉 Caddy 里的旧 jk 站点

隧道通了，但 Caddy 还在后台一遍遍重试拿证，白刷日志，得停掉。动手前先备份：

```bash
cp /etc/caddy/Caddyfile /etc/caddy/Caddyfile.bak.20261110-tunnel
```

然后用一段 Python 按“花括号配对”把 jk 的整个站点块删掉：

```bash
python3 - <<'EOF'
path = '/etc/caddy/Caddyfile'
lines = open(path).read().splitlines(keepends=True)
out, skipping, depth = [], False, 0
for line in lines:
    if not skipping and line.strip().startswith('monitor.example.com') and line.rstrip().endswith('{'):
        skipping, depth = True, 1
        continue
    if skipping:
        depth += line.count('{') - line.count('}')
        if depth <= 0:
            skipping = False
        continue
    out.append(line)
open(path, 'w').writelines(out)
EOF
```

接着校验、重载：

```bash
caddy validate --config /etc/caddy/Caddyfile
systemctl reload caddy
```

这里有个坑要重点说：**如果 jk 是 Caddyfile 里唯一的站点，删完之后文件就空了**，`caddy validate` 会报 `adapting config using caddyfile: EOF`，reload 跟着失败。这时候旧配置还在内存里跑着、还在重试证书——你以为删干净了，其实什么都没变。本次实测就是这个情况。

既然 Caddy 在这台主机上已经没有任何站点可服务了，那就别留恋，直接停用：

```bash
systemctl stop caddy
systemctl disable caddy
```

验证：`systemctl is-active caddy` 得到 inactive，`systemctl is-enabled caddy` 得到 disabled；`ss -tlnp` 里只剩 :3001（Uptime Kuma），80/443 不再监听。空的 Caddyfile 留在原地没删，备份文件也留着，Uptime Kuma 本身一行没动，3001 继续监听。

### 步骤 8：验证（必须全过）

链路切完了，四条命令逐条跑：

```bash
curl -s -o /dev/null -w 'HTTP=%{http_code}\n' https://monitor.example.com/
curl -sL https://monitor.example.com/ | grep -o '<title>Uptime Kuma</title>'
echo | openssl s_client -connect monitor.example.com:443 -servername monitor.example.com 2>/dev/null | openssl x509 -noout -subject -issuer -dates
curl -s -o /dev/null -w 'HTTP=%{http_code}\n' http://<源站公网IP>:3001/
```

逐条说预期：

- 第一条：预期 302，未登录访问首页会跳到登录页；
- 第二条：跟着跳转拿到登录页 HTML，预期匹配到 `<title>Uptime Kuma</title>`；
- 第三条：看证书。预期 subject 是 `CN = example.com`，issuer 是 Let's Encrypt，也就是 Cloudflare 边缘的证书。重点在这条命令不带 `-k`，握手能完整走下来，本身就说明证书链是可信的；
- 第四条：原直连 `http://<源站公网IP>:3001/`，预期还是 302，老路没受这次改动影响。

另外两项验证：

1. 用 socket.io 客户端连 https://monitor.example.com，admin 账号登录，本次实测返回 `LOGIN_OK_true`；
2. 查 Uptime Kuma 数据库的最新心跳，3 项监控应全为 `status=1`（UP）：

```bash
sqlite3 /opt/uptime-kuma/data/kuma.db 'SELECT monitor_id, status, MAX(time) FROM heartbeat GROUP BY monitor_id;'
```

一个注意事项：从 VM 的出口代理测 HTTPS 会失真，因为代理会改写证书，看到的 issuer 不一定是真实的边缘证书。本次验证全部是在华为云主机本机上做的，数据可信。

**验证结果汇总（2026-11-10 03:30–03:33）：**

| 验证项 | 预期 | 结果 |
| --- | --- | --- |
| DNS 解析 | Cloudflare IP | 2606:4700:3030::ac43:a934、2606:4700:3034::6815:5764 ✓ |
| https://monitor.example.com/ | 打开登录页 | 302 → 200 /dashboard，匹配到 `<title>Uptime Kuma</title>` ✓ |
| 证书 | Cloudflare 边缘证书，不用 -k | CN=example.com，签发者 Let's Encrypt（YE2），2026-10-12 至 2027-01-10 ✓ |
| 登录 | 成功 | LOGIN_OK_true ✓ |
| 3 项监控 | 全 UP | DB 最新心跳全为 status=1（03:31–03:32）✓ |
| http://<源站公网IP>:3001 | 仍可用 | HTTP 302（与改前一致）✓ |
| cloudflared 服务 | active + enabled，4 条连接 | active/enabled，connIndex 0–3 均已注册（QUIC）✓ |
| Caddy | 已停用，不再重试证书 | inactive/disabled，80/443 不再监听 ✓ |

上面四条命令的实跑输出：

![](/img/posts/cloudflare-tunnel-weibeian/cloudflare-tunnel-weibeian-01-verify.png)

---

## 踩过的坑

### 坑 1：DNS 还没加上就急着拿证

**现象**：03:08、03:09、03:11 三轮拿证，全部报 DNS NXDOMAIN。（这三轮卡在 DNS 解析这一步；后两轮见坑 2，卡在挑战验证。）

**原因**：当时 DNS 记录压根还没加上，去查当然查不到。

**解法**：先在 DNS 服务商那里把记录加上，等全球生效，再回来跑拿证流程。

**当时怎么发现的**：三轮失败之后我没急着改任何东西，先把日志时间和自己的操作时间对了一遍，发现三轮失败全发生在加记录之前——这不是故障，是时序问题，纯粹是我手快了。

### 坑 2：DNS 生效了，挑战还是失败

**现象**：03:13、03:18 两轮，Caddy 日志里能看到 `served key authentication`——挑战响应确实发出去了——但 TLS 挑战报 `Connection reset by peer`，HTTP 挑战报 `Invalid response …: 403`。两轮失败模式一字不差。

**原因**：入方向的 80/443 被网络层拦截。HTTP 请求被改向到一个拦截页，返回 403；TLS 握手则在按 SNI 识别出域名之后被直接重置。

**解法**：不再修 Caddy 配置，换路线，改走 Cloudflare Tunnel。

**当时怎么发现的**：两轮失败一模一样，一个字都不差。偶发故障不可能这么整齐；而且挑战响应明明已经发出去了，说明服务端没问题，问题出在链路中间。

### 坑 3：一度以为是 Caddy 配置写错了

**现象**：拿证失败后，我的第一反应是改 Caddy 配置、换挑战方式。

**原因**：没有先定位阻塞点，全凭感觉改配置。

**解法**：事后回看，FRP 自定义端口 28443 是通的——同一台主机、换个端口就通，这是定位网络层拦截的关键旁证。

**当时怎么发现的**：挑战响应已发出、两轮失败一模一样，说明服务端没问题；再结合 28443 通的旁证，问题只能在链路中间。

### 坑 4：Caddy 删站后空文件，validate 报错

**现象**：删完 jk 站点块，`caddy validate` 报 `adapting config using caddyfile: EOF`，reload 失败。

**原因**：jk 是 Caddyfile 里唯一的站点，整个块删掉之后文件成了空文件，Caddy 解析不出任何配置。

**解法**：不要硬往空文件里塞一个占位站点凑数。Caddy 在这台主机上已经没有站点可服务了，直接 `systemctl stop caddy`、`systemctl disable caddy` 停用，最干净。

**当时怎么发现的**：validate 报 EOF 的那一刻才反应过来——文件里本来就只有 jk 一个站点，删掉就是空的。而此时旧配置还在内存里跑、还在重试证书，停用服务才是唯一干净的收尾。

### 坑 5：以为 DNS-01 能救场

**现象**：HTTP-01 和 TLS-ALPN-01 都走不通的时候，很容易冒出一个念头：换 DNS-01 拿证书总行了吧？DNS 记录又不走 80/443。

**原因**：DNS-01 只能解决“拿证书”，解决不了“打不开”。就算证书顺利到手，访客连 https://monitor.example.com 的 443 端口时，仍会因为未备案被 SNI 拦截、直接重置——证书有了，页面照样打不开。

**解法**：不要单独采用 DNS-01。要解决的是访问问题，得让流量绕开 80/443 上的直连拦截，Tunnel 干的正是这件事。

**当时怎么发现的**：把“拿证”和“访问”拆开来想，才想明白这一层——证书只是入场券，路不通，证拿到了也没用。

## 注意事项

路线切完并不意味着一劳永逸，下面这几点是我收拾完现场之后特意记下来的，每一条都值得留意。

- **Tunnel 凭据的位置和保管**：~/.cloudflared/ 目录下有三样东西——cert.pem 是账号授权 token，<tunnel-id>.json 是 Tunnel 凭据，config.yml 是 ingress 配置，权限都是 600，只存在主机上。这三样不进聊天、不进普通文件、不推送，谁来问也不给。
- **服务自启**：cloudflared 和 Uptime Kuma 都是 systemd 服务，开机自启；caddy 已停用，主机重启后不再起来。也就是说重启机器之后，新路线照常在，旧路线不会自己爬起来。
- **以后新增域名，复用这套方法**：同一台主机、同一个 Tunnel 就够了，在 config.yml 里多加一条 ingress 规则（每个 hostname 一条），再执行 cloudflared tunnel route dns 加上新域名，config 改完 systemctl restart cloudflared 生效。不用每个域名都新建一个 Tunnel。
- **自定义端口是兜底，不是正解**：比如 https://monitor.example.com:8443 配上自签证书也能通，但违背了“不带端口访问”的要求，只能当兜底，万不得已再拿出来救急。
- **安全组 80/443 规则留着**：Tunnel 不用入方向的 80/443，但之前加的规则我没删。留着无害，算备用，万一以后要换回常规路线，省得重新配。
- **Caddy 还在主机上**：二进制和备份都留着，只是服务停用了。以后如需恢复 Caddy 反代，把备份拷回覆盖空文件，再 systemctl enable --now caddy 即可——但未备案状态下它仍然拿不到证书，这点心里要有数。
- **两条路线不要抢同一个主机名**：同一台主机上，别让 Caddy 和 Tunnel 同时盯着一个域名。路线切完，旧路线要收尾干净，否则旧服务还在后台重试证书，日志被刷屏是小事，出问题时两头干扰才难受。

## 复盘

这一趟下来，有三件事我觉得做对了，也有几句话想留给后面踩坑的人。

### 做对的三件事

**第一件，先定位再换路线。** 拿证失败之后，我没有一头扎进去继续改 Caddy 配置，而是先看旁证：FRP 的自定义端口 28443 是通的。同样是这台源站，端口一换就通，说明拦截只针对 80/443，根因被钉死在网络层。定位清楚了，才换路线。

**第二件，选出站隧道，不再冲入方向端口。** 入方向 80/443 被拦是网络层的规则，靠调配置绕不过去；而出站建连直接让拦截无从下手。想通这一点之后，Tunnel 在我这里就不是“再试一个方案”，而是唯一说得通的方向。

**第三件，收尾干净。** 旧路线是停用服务，不是留着空转；八项验证全过才算完；备份留着，随时可以回滚。切路线最怕留尾巴，尾巴一多，下次出新问题都不知道该查哪条线。

### 给后来人的建议

> 拦截在网络层，配置绕不过去。想明白这一层，换路线不叫认输，叫止损。

- **证书失败，先看验证请求进没进来。** 翻日志，看有没有外网请求打进来、挑战响应发出去了没有。没进来就是网络没通，别在证书配置上打转——配置改一百遍，请求进不来照样白搭。
- **“拿证”和“访问”是两件事。** 证书到手不等于页面能打开。DNS-01 这类只解决拿证的办法，救不了访问的问题，别指望换个签发方式就能绕过去。
- **动手前先确认自己的组合。** 域名备没备案、服务器在不在大陆——这两个条件凑齐了，Caddy 加 Let's Encrypt 这条路就不用试了，直接走 Tunnel，省下几个晚上的折腾。

## 总结

- 域名未备案加服务器在大陆，入方向 80/443 会被网络层拦截，证书验证走不通，不是配置问题。
- 拦截只针对 80/443 标准端口，自定义端口不受影响，结合旁证定位根因最快。
- 出站隧道绕开入方向拦截，证书和续期都交给边缘，源站不用自己管证书。
- 旧路线切完要收尾干净，停服务、留备份、逐项验证，验证全过才算真正上线。

---

以上，全文完。

最后认识一下，我是 Liyu，一名 AI 实践爱好者，会不定期记录我的学习过程，期待你的关注和分享。
