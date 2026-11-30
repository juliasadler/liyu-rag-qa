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
20 题（15 站内 + 5 站外），跑 `python eval/run_eval.py`，指标见 eval/report.json：Recall@4、关键词通过、拒答率、平均延迟。

## 安全
密钥只走 .env（不进仓库/镜像）；演示站用独立低额度网关 key；只答知识库范围；容器不挂敏感目录。
