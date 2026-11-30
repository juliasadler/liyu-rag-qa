# 过程记录（复盘与简历复述用）

版本：v1（2026-12-01）

## 背景与目标
网络工程本科生补 AI 框架层实操证据：用自有 69 篇技术文章做语料，自建 LangChain RAG 问答并上线演示站，产出可开源仓库 + 评测数字 + 实测文章，面试时每层能深挖。

## 关键决策（收益/风险）
- 框架选 LangChain 自建而非 Dify/Coze：全自有代码可开源、每层可讲；代价是自己写切分/检索/限流。
- 嵌入走 fastembed/ONNX 跑 bge-small-zh 而非 PyTorch：镜像小、1.5G 内存内稳；风险是效果需评测验证。
- 后端放内网 .68 经 Tunnel 暴露而非云主机：资源够、零新增成本；风险是家宽可用性，靠 Tunnel 只开单服务 + 容器隔离控风险。
- LLM 走自有网关 auto/qwen3.8-flash（2026-12-01 实测 1.6s、89 tokens）：快且省；Ling-3.0-flash 实测空回复已排除，glm-5.3-flash 作备选。
- 拒答策略：相似度阈值 0.35 + 系统提示双保险，宁可拒答不编造（演示站可信度优先）。

## 时间线
- 2026-11-30 招聘旁聊三路调研定方案（LangChain + ai.liyu777.dpdns.org + .68）。
- 2026-12-01 01:06 本对话启动；01:07 核查 .68/语料/Tunnel；01:08 计划落文档；01:09 用户选全速上线；01:10 网关模型实测选型；01:11 评测集 20 题产出（子 agent）；随后搭工程代码。

## 踩坑（持续补）
- VM 直连网关公网域名 403：改从 .68 本机调 127.0.0.1:3425（容器同机走内网地址），不硬试公网链路。
- caller-keys.json 是 list 结构（name/secret），不是 dict，探针第一版取错字段。

## 简历复述要点（做完后填数字）
- 切分策略、召回策略、阈值拒答、评测四指标、容器资源上限与 Tunnel 安全边界，逐项对应 README 与 eval/report.json。

## 收尾（2026-12-01 02:35）
- 演示站上线：ai.liyu777.dpdns.org（Pages）+ api-ai.liyu666.dpdns.org（Tunnel→.68 容器 127.0.0.1:18080）。
- 评测（glm-5.3-flash）：Recall@4 12/15、关键词 10/15、拒答 4/5、平均延迟 4.06s；失败案例见 eval/report.json 与 README。
- 验收 15 项全过（《上线验收测试清单.md》）；用户实测发现的 CORS 漏测 pages.dev、Markdown 未渲染两问题已修复复测。
- 安全：限流 10 次/分/IP、输入 500 字、/admin/reindex 需 token（无 token 403）、容器只读+独立网络+posts 只读挂载、演示 key 仅限两个 flash 模型、.env 600、密钥未进仓库、前端安全头已加。
- 回滚：docker compose down 停服务；Tunnel 配置备份 config.yml.bak-20261201-rag；网关 key 备份 caller-keys.json.bak-20261201-011234-ragdemo。

- 持久化（2026-12-01 02:37）：容器 restart=unless-stopped + docker 开机自启，向量库在 volume、语料只读挂载，重启后自动恢复；cloudflared 原为手工 nohup（重启不自起），已补 systemd user 服务（~/.config/systemd/user/cloudflared.service，enable + linger=yes），下次开机自动拉起隧道。当前运行中的 cloudflared 未动，公网 health 与网关回归验证正常。
