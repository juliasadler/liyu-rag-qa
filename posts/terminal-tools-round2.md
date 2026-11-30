---
title: 终端/办公工具第二组：timewarrior + git-filter-repo + pre-commit + trafilatura + monolith
date: 2026-11-27
desc: 2026-11-11 同日给本地工具箱补齐五个缺口的闭环实测：timewarrior 时间统计、git-filter-repo 历史清理、pre-commit 提交拦截、trafilatura 正文抽取、monolith 整页归档，全部先在临时目录或测试仓库验证后才登记。
summary: 实战复盘
cover: /img/posts/terminal-tools-round2/cover.webp
why: 选题库 6.65 分条目；双队列已空自动续写，高分库存保护降格取 6.5 档最高分。
---

这篇文章记录 2026-11-11 当天给本地工具箱补上的五个工具：timewarrior、git-filter-repo、pre-commit、trafilatura 和 monolith。它们与此前的《终端效率四件套》构成上下篇。五个工具都先在临时目录或测试仓库里跑通完整闭环，才登记进工具索引，全部纯本地运行，不需要账号，也没有数据上传。读完你能拿到每个工具的安装与验证步骤、实测数字，以及几个可以直接绕开的坑。

## 为什么做这个

上篇的四个工具用了一段时间后，有五件事仍没有工具接手：

- 时间统计：已有的待办工具只管任务，不统计时间花在了哪里。
- 历史清理：已有的防误推拦截只拦当前这一次推送，敏感文件一旦进了提交历史，就清不掉。
- 提交拦截：防误推检查要靠人工想起来去跑，漏跑就等于没有。
- 正文抽取：已有的文档转换工具只管 Office 和 PDF，网页正文抽取是空白。
- 整页归档：资讯原文想离线保存，没有对应工具。

五个缺口分别对应五个工具。选型只设三条约束：纯本地运行，不要账号，不上传数据；能在临时目录或测试仓库里完整验证，不碰真实数据；验证结果可检查，比如返回码、字节数、计数，而不是“看起来能用”。没有走完闭环的工具不登记进工具索引。

这些工具大多是社区里广为人知的选择，本文不宣称任何首创，只记录方法和实测结论。

## 工具环境

| 工具 | 用途 | 版本/说明 |
| --- | --- | --- |
| timewarrior | 命令行时间统计 | 1.10.0（2026-08-02 发布），MIT 许可，GitHub 1,669 星；源码编译 |
| git-filter-repo | 重写 Git 历史 | 单个 Python 脚本，212,278 字节，GitHub 13,503 星；版本号输出为短提交哈希 |
| pre-commit | 提交前自动运行检查 | 4.7.0，GitHub 15,690 星；独立虚拟环境 |
| trafilatura | 网页正文抽取 | 2.3.1，Apache-2.0 许可，GitHub 7,118 星；独立虚拟环境 |
| monolith | 网页整页归档为单个 HTML | 2.12.0（2026-11-02 发布），CC0 许可，GitHub 15,599 星；单个静态二进制，8,276,120 字节 |

构建与运行依赖：cmake 和 C++17 编译器（编译 timewarrior）、git、curl，其中 git 与 curl 系统自带即可。下载统一经镜像取得，再核对大小与哈希。Python 类工具各装进独立虚拟环境，测试一律在临时目录或测试仓库里做。

## 怎么做的

### timewarrior：给时间花销记账

采用源码编译安装。源码包 338,288 字节，对官方公布的 sha256 比对通过后才解压。构建依赖 cmake 和支持 C++17 的编译器。装到工具箱的 tools 子目录，删除时只需删一个目录，无需管理员权限。

```bash
sha256sum timew-1.10.0.tar.gz        # 与官方公布值比对
tar xf timew-1.10.0.tar.gz && cd timew-1.10.0
PREFIX="$TOOLBOX/tools/timewarrior"
cmake -DCMAKE_BUILD_TYPE=release -DCMAKE_INSTALL_PREFIX="$PREFIX" .
make
make install
```

cmake 配置、make 构建、make install 安装三步的返回码均为 0，`timew --version` 输出 1.10.0。随后做一次完整计时闭环，数据目录指向临时目录，不碰真实数据。

```bash
export TIMEWARRIORDB="$(mktemp -d)"
timew start 写文章
sleep 65
timew stop
timew summary
timew export
```

- 开始计时输出 Tracking 加中文标签，中文显示正常。
- 65 秒后停止，输出 Recorded 0:01:05。
- 当日汇总 1 条记录，合计 0:01:05。
- 导出的 JSON 含 id、start、end、tags 四个字段。

数据以纯文本存放，便于查看、备份和迁移。

### git-filter-repo：把已进历史的文件真正清掉

单个 Python 脚本，212,278 字节，文件哈希与官方仓库一致。放进工具箱 tools 下的独立目录并加入 PATH，git 就能把它当子命令 `git filter-repo` 调用。已有的防误推拦截只管当前这次推送，敏感文件进了提交历史后，光删文件没用，只能重写历史。改写是破坏性操作，所以测试仓库专门构造：2 个提交，一个含带示例敏感标记的 secret.txt，另一个是普通文件。

```bash
wc -c git-filter-repo
sha256sum git-filter-repo            # 与官方仓库文件比对
chmod +x git-filter-repo
mkdir -p "$TOOLBOX/tools/git-filter-repo"
cp git-filter-repo "$TOOLBOX/tools/git-filter-repo/"
export PATH="$TOOLBOX/tools/git-filter-repo:$PATH"
git filter-repo --version
```

先做镜像备份，再从全新克隆里运行清理：

```bash
git clone --mirror test-repo backup-test-repo.git   # 先备份
git clone --no-local test-repo work && cd work      # 全新克隆
git log --all -p | grep -c "示例敏感标记"             # 改写前
git filter-repo --invert-paths --path secret.txt
git log --all -p | grep -c "示例敏感标记"             # 改写后
ls
```

改写前，全历史文本搜索（`git log --all -p` 管道 `grep -c`）计数为 1。运行后 2 个提交被重写，工作区只剩普通文件，同一搜索计数为 0。文件本身和历史残留同时被清除。

### pre-commit：把检查接进提交动作

pre-commit 4.7.0 装进独立虚拟环境。测试只用本地 hook：一个小脚本扫描暂存文件里有没有示例敏感标记，有就以退出码 1 结束。防误推检查靠人工跑，是因为它不在任何自动流程里，挂到 `git commit` 上就不再依赖记忆。正式接线时，脚本换成自写的敏感信息检查脚本。

```bash
python3 -m venv tools/pre-commit/venv
tools/pre-commit/venv/bin/pip install pre-commit==4.7.0
```

配置文件放在测试仓库根目录：

```yaml
repos:
  - repo: local
    hooks:
      - id: check-marker
        name: 检查示例敏感标记
        entry: tools/pre-commit/check_marker.sh
        language: system
```

脚本内容：

```bash
#!/usr/bin/env bash
if grep -l "示例敏感标记" "$@"; then
  echo "拦截：发现示例敏感标记，请移除后再提交"
  exit 1
fi
```

在测试仓库里依次执行：

```bash
git init
pre-commit install
echo clean > ok.txt && git add ok.txt && git commit -m "clean"
echo "示例敏感标记" > bad.txt && git add bad.txt && git commit -m "bad"
pre-commit run --all-files
```

`pre-commit install` 显示已装到仓库的 hooks 目录；干净文件的提交通过；含标记文件的提交被拦截，hook 退出码为 1 并输出拦截提示；手动全跑同样被拦截。

### trafilatura：把网页正文抽出来

trafilatura 2.3.1 装进独立虚拟环境。先用 curl 取回网页 HTML，再交给 trafilatura 抽取。它自带的抓取功能在本机失败（见踩过的坑），分成两步后，网络问题由 curl 处理，trafilatura 只负责抽取。

```bash
python3 -m venv tools/trafilatura/venv
tools/trafilatura/venv/bin/pip install trafilatura==2.3.1

curl -sL "$EN_URL" -o en.html
curl -sL "$ZH_URL" -o zh.html
```

抽取走 API：

```python
import trafilatura

for name in ("en.html", "zh.html"):
    with open(name, encoding="utf-8") as f:
        print(name, len(trafilatura.extract(f.read())))
```

英文维基页面抽出 26,293 字符，中文维基页面抽出 4,624 字符。批量模式走 CLI：把下载好的 HTML 放进一个目录，用目录输入参数处理，两个文件分别得到 26,384 与 9,852 字节的干净文本。

```bash
trafilatura --input-dir html/ --output-dir out/ --output-format txt
wc -c out/*
```

抽取链路全部通过，抓取链路受限，所以标准用法定为“curl 取 HTML，再抽取”。

### monolith：把整页存成一个文件

monolith 2.12.0 是单个静态二进制，8,276,120 字节，与官方发布资产的大小一致，放进工具箱 tools 下的独立目录即可使用。普通“另存为”会留下一堆附属文件，monolith 把样式、图片内嵌进同一个 HTML，一个文件就是一份完整归档。

```bash
wc -c monolith
chmod +x monolith
monolith --version
```

先用带样式和图片引用的本地测试页：

```bash
monolith local.html -o local-archive.html
wc -c local-archive.html
grep -c "data:image" local-archive.html
```

得到单个 371 字节的文件，样式已内嵌，图片已转成 base64 内嵌。再测远程示例页：

```bash
monolith "$PAGE_URL" -o remote.html
wc -c remote.html
grep -i "<title>" remote.html
```

得到 2,674 字节的文件，含页面标题文字。它与 trafilatura 互补：monolith 保存原文的完整样子，trafilatura 抽取可读正文。

## 踩过的坑

### trafilatura 自带抓取失败：SSRF 拦截与 SOCKS 协议

直接让 trafilatura 抓取网址，请求失败，报错提示目标地址非法。补装缺失的依赖后仍然失败，只是错误换了一种。

前一种失败的原因是：本机出口走 HTTP CONNECT 代理，代理地址是私有地址，trafilatura 内置的 SSRF 保护会把私有地址当作非法目标拦下。后一种的原因是：它的代理支持只认 SOCKS，与 HTTP CONNECT 协议对不上。

我没有绕过保护，改成两步：curl 取回 HTML，再让 trafilatura 只做抽取。如果出口是 SOCKS 代理，可能不会遇到后一种，我没有验证过。

### 命令行输入参数用错对象

把已下载的 HTML 文件传给输入参数，得到报错或空输出。原因是输入参数要的是网址清单文件（每行一个网址），不是 HTML 文件，输出格式参数也只接受固定取值。单个 HTML 用标准输入重定向（`trafilatura < en.html`），批量处理用目录输入参数。

### pre-commit 配置里的旧式 stages 写法报弃用警告

运行时出现弃用警告，提示配置里旧式的 stages 写法已过时。正式接线时去掉这一行，上文的配置已不含它。该警告不影响本轮结果。

### git-filter-repo 拒绝运行，且版本号看起来不对

在不是干净克隆的仓库里运行，git-filter-repo 拒绝执行。它要求从全新克隆运行，防止改写时丢失本地未同步的内容，否则必须加强制参数，所以从全新克隆运行、不加强制参数更安全。另外，`git filter-repo --version` 输出的是短提交哈希，而不是 2.x 这样的语义版本号，这是单文件分发的正常表现，确认版本要核对文件大小与哈希。

## 注意事项

- 改写历史是破坏性操作。运行 git-filter-repo 前先做镜像备份并确认可用；清理命令的路径参数和要接入 pre-commit 的真实检查脚本，都先在测试仓库里验证，再碰真实仓库。
- 只在没有其他人基于旧历史工作的仓库上使用 git-filter-repo，改写后别人手里的旧历史和新历史对不上。
- pre-commit 的 hook 只在装了它的仓库里生效，每个要保护的仓库都要单独安装。远程 hook 首次运行需要联网拉取，本地 hook 没有这个问题；我只测了本地 hook，没有验证远程 hook。
- 编译 timewarrior 前确认有 cmake 和支持 C++17 的编译器，文档工具缺失不会让构建失败。
- 出口走代理时，不要指望 trafilatura 自带抓取，按“curl 取 HTML 再抽取”两步走。
- monolith 遇到重度依赖 JS 渲染的页面，归档可能缺内容，先渲染成本地 HTML，或加参数走浏览器。
- 归档和抽取的网页要留意版权与使用范围，仅限个人离线阅读与整理。

## 复盘

### 做对的事

先定缺口，再选工具。每个工具都对应一句说得清的话：“已有工具只管 X，Y 没人管”。写得出这句话，才知道装完后该验证什么。

先隔离验证，再登记。五个工具都跑完闭环才进索引。timewarrior 的 65 秒计时和 Recorded 0:01:05，git-filter-repo 的 1 变 0，pre-commit 的退出码 1，这些数字让“能用”有了可核对的证据。

下载必核对。timewarrior 校验 sha256，git-filter-repo 核对文件哈希，monolith 核对大小。经镜像取得的文件，多这一步没有成本，少这一步出问题很难追查。

遇到限制就改流程，不硬抠工具。trafilatura 的抓取在本机走不通，我没有改它的安全保护，而是拆成两步，让每个工具只做擅长的事。

### 给后来人的建议

- 验证要有可计数的结果，改写前后的搜索计数、字节数、退出码，都比肉眼看一眼可靠。
- 人工靠记忆执行的检查迟早会漏，能挂到提交动作上的就挂上去。
- 一个工具的“抓取”和“处理”往往可以拆开，网络环境的问题就不会连带影响处理环节。
- 看到陌生的警告和异常输出，先查它是不是该工具的正常表现（比如短哈希版本号），再决定是否处理。

## 总结

1. 补工具之前先写清缺口，一个缺口对应一个可验证的结果。
2. 清理已入库的敏感文件，只能靠重写历史。
3. 自动拦截要接进提交动作。
4. 工具的自带抓取受网络环境限制时，拆成“curl 取回加本地处理”两步最稳。
5. 整页归档与正文抽取互补，一个保留原样，一个提取可读文本。

---
以上，全文完。

最后认识一下，我是 Liyu，一名 AI 实践爱好者，会不定期记录我的学习过程，期待你的关注和分享。