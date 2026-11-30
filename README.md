# liyu-rag-qa

基于个人技术站 69 篇文章的 RAG 问答演示：LangChain + Chroma + FastAPI，Docker 化部署，嵌入用本地 bge-small-zh（fastembed/ONNX），生成走自有 AI 网关（OpenAI 兼容接口）。

演示站：https://ai.liyu777.dpdns.org ｜ 个人站：https://liyu777.dpdns.org

## 架构
- 语料：个人站 Markdown 文章（frontmatter 存标题/日期/链接元数据）
- 切分：先按 Markdown 标题（##/###）切，再按 800 字/重叠 100 字二次切，短于 30 字的碎片丢弃
- 嵌入：BAAI/bge-small-zh-v1.5，fastembed ONNX 本地推理（无 GPU、内存友好）
- 检索：Chroma 余弦相似度 Top-4，相似度 <0.35 视为无依据直接拒答（防编造）
- 生成：LangChain 链 + 网关 LLM（temperature 0.2），系统提示限定只依据片段回答并标注引用编号
- 服务：FastAPI，输入限长 500 字、按 IP 限流 10 次/分钟、CORS 只放演示站域名
- 部署：单容器（内存 1.5G / CPU 2 核上限、只读根文件系统、独立网络），经 Cloudflare Tunnel 暴露，不开入站端口

## 本地复现
```bash
cp .env.example .env   # 填网关地址与 key
mkdir -p posts && cp 你的Markdown文章/*.md posts/
docker compose up -d --build
docker compose exec rag python ingest.py
curl -X POST localhost:18080/chat -H 'Content-Type: application/json' -d '{"question":"注册账号的标准流程是什么？"}'
```

## 评测
20 题（15 站内 + 5 站外），跑 `python eval/run_eval.py`，指标见 eval/report.json。

实测结果（2026-12-01，69 篇语料、1099 chunks，大模型 glm-5.3-flash 经自有网关）：

| 指标 | 结果 |
|---|---|
| Recall@4 | 12/15 |
| 关键词通过 | 10/15 |
| 站外拒答 | 4/5 |
| 平均延迟 | 4.06 秒（向量检索仅 0.06–0.12 秒，延迟主要在大模型生成） |

失败案例：MCP 配置、SQL 注入两题未召回期望文章；开源 PR 题召回同主题另一篇（标注按 slug 严格判定）；「推荐股票」站外题因站内有量化交易文章、片段过阈值未拒答。

## 嵌入模型获取
fastembed 0.4.2 中 bge-small-zh-v1.5 的官方下载源已失效（GCS 对象 AccessDenied）。构建前手动从 Hugging Face 镜像下载 `Qdrant/bge-small-zh-v1.5` 的模型文件（model_optimized.onnx、config.json、tokenizer.json、tokenizer_config.json、special_tokens_map.json、vocab.txt、ort_config.json）到 `model-cache/fast-bge-small-zh-v1.5/`，Dockerfile 会 COPY 进镜像并在构建时验证加载。模型文件约 95MB，不进仓库（已 gitignore）。

## 安全
密钥只走 .env（不进仓库/镜像）；演示站用独立低额度网关 key；只答知识库范围；容器不挂敏感目录。

## 长期维护与启动恢复
部署形态：前端 Cloudflare Pages（静态页，平台托管）；后端 Docker 容器（宿主机），经 Cloudflare Tunnel 暴露，端口只绑 127.0.0.1。

重启恢复（已配置，宿主机重启后自动恢复，无需人工介入）：
- Docker 服务开机自启；容器 `restart: unless-stopped`，向量库在命名 volume 中，语料只读挂载，重启不丢数据
- cloudflared 以 systemd user 服务运行（`~/.config/systemd/user/cloudflared.service`，已 enable 且开启 linger），开机自动拉起隧道；不要再手动 nohup 起第二个实例

日常维护：
- 健康检查：`curl https://<后端域名>/health`
- 更新语料：替换 posts 目录文章后调 `POST /admin/reindex`（需 ADMIN_TOKEN），或在容器内重跑 ingest
- 看日志：`docker logs -f liyu-rag-qa`；看资源：`docker stats liyu-rag-qa`（上限内存 1.5G、CPU 2 核）
- 回滚：`docker compose down` 停服务；Tunnel 与网关 key 的改动均有带时间戳备份，按备份恢复即可
