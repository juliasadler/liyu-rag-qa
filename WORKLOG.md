# WORKLOG — LangChain 自建 RAG 问答

- 2026-12-01 01:06 用户指令：现在启动项目（原定 12-21 后，提前）。
- 2026-12-01 01:07 现状核查（tmux rag68check/rag68check2）：.68 12核/15G(可用5.5G)/磁盘剩27G，Docker 28.3.1 无运行容器；Tunnel magpie 仅 magpie.liyu666.dpdns.org 一条 ingress；18080 空闲。语料 69 篇 md 约 76 万字（~/workspace/your_files/liyu777-site/src/posts）。
- 2026-12-01 01:08 输出《实施计划与验收标准.md》v1，等用户确认启动范围/嵌入路线/域名/仓库名/模型后动手搭骨架。
- 2026-12-01 01:09 用户选 B 全速上线；01:10 授权多 agent + 网关模型协同；01:12 明确协调者负责规划/验收、跑完全程、不影响现有服务、做好备份回滚。
- 2026-12-01 01:10 网关模型实测（.68 本机 3425）：qwen3.8-flash 1.6s OK 定主用，glm-5.3-flash 2.5s 备选，Ling-3.0-flash 空回复排除。VM 公网域名调网关 403，改走 .68 本机。
- 2026-12-01 01:11 子 agent 产出评测集 eval/questions.json（15+5，已校验）；协调者写完 app/rag.py、app/main.py、Dockerfile、compose、前端、eval/run_eval.py、README。
- 2026-12-01 01:12 网关新增独立受限 key rag-demo（仅 qwen3.8-flash/glm-5.3-flash 两模型，备份 caller-keys.json.bak-20261201-011234-ragdemo，热加载后新 key 与 owner 均验证 200，key 只存 .68 ~/rag-demo-key.txt 0600）。
- 2026-12-01 01:12 本地 venv 装依赖+建库进行中（tmux ragbuild）。
- 2026-12-01 01:14 本地切分验证：1099 chunks、69 篇全覆盖（avg 309 字）；VM 下 fastembed 模型失败（GCS 不通），建库改到 .68 做。
- 2026-12-01 01:15 代码包传 .68 ~/liyu-rag-qa，.env 已写（600，key 不出 .68）；GitHub 公开仓 juliasadler/liyu-rag-qa 已建并推送，密钥扫描干净。
- 2026-12-01 01:18 构建改 pip 清华镜像 + 7897 代理下模型，.68 tmux ragbuild68 跑（SSH 断不中断），日志 ~/liyu-rag-qa/build.log。
- 2026-12-01 01:29 镜像构建成功（884MB，pip 清华镜像 + 模型离线打包）；slowapi 参数名坑修复后容器健康检查通过。
- 2026-12-01 01:35 Cloudflare Pages 项目 liyu-rag-qa 已建并部署前端，自定义域名 ai.liyu777.dpdns.org 已添加（initializing）。
- 2026-12-01 01:36 向量建库 ingest 进行中（1099 chunks CPU 嵌入）。
