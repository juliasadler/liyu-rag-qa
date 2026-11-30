---
title: 本地离线播客配音链：demucs 提干声 + piper 合成 + 响度标准化出厂
date: 2026-11-24
desc: demucs 提干声、piper 离线合成中文配音、ffmpeg 删静音、ffmpeg-normalize 统一到 -14 LUFS：一条纯 CPU 的本地播客配音链，安装和取模型之后推理阶段无需联网、无需 key，含实测数字与 5 个安装坑。
summary: 实战复盘
cover: /img/posts/podcast-voice-chain/cover.webp
why: 选题库 6.8 分条目；与《AI 配音会"装死"？TTS 6 个坑》形成云端 vs 本地对照，专写离线链路的选型与安装坑。
---

上一篇复盘里，我把云端 TTS 做播客配音踩过的坑挨个写了一遍：敏感词直接死寂、专业术语被硬读、后端随机停顿，最后只能靠后处理脚本兜底。那篇文章发出去之后，我一直在想：能不能把整条配音链搬到本地，离线跑通，摆脱联网、额度、审核这些不可控因素。结论是：可以。我用 demucs 做人声分离、piper 做中文语音合成、ffmpeg 删静音、ffmpeg-normalize 统一响度，四件工具搭成一条纯 CPU 的本地配音链，安装和取模型之后，推理阶段无需联网、无需 key。这篇文章记录这条链的选型、安装与各环节小样实测：各环节独立测试，未整体跑通。

## 为什么做这个

我的需求很具体：一段带背景音乐的原始素材，先把人声提出来，再配上本地合成的中文旁白，混音后删掉静音、统一响度，直接出厂。

云端 TTS 的问题，上一篇的坑里已有记录，这里只列事实：要联网，断网即停；要花额度，做长节目时心里总在算钱；敏感词直接静音，提交前先单句实测才能预判；后端停顿是随机的，不同脚本版本合成同一份文本，断句位置都不一样，后处理脚本没法稳定兜底。

这四个痛点归结起来都是同一件事：链路的关键环节不在自己手里。所以这轮我给定了三条硬约束：本地推理离线；纯 CPU 可用；每一步先跑小样，能拿出实测数字。

demucs 的推理在 CPU 上跑得动，piper 本来就是为离线合成设计的，ffmpeg-normalize 只是 ffmpeg 的封装——三件工具推理时没有一件需要联网调 API。敏感词？本地模型没有云端审核层，理论上照读不误，但我没逐词实测（这反过来要求我自己先试听，注意事项里会讲）。停顿随机？piper 这句合成没出现云端那种死寂，但只跑了一次，未做一致性实测。

代价也要说清楚：本地链合成质量上限不如顶级云端 TTS，CPU 推理也有瓶颈；但对反复迭代、批量处理的配音场景，可控比惊艳更重要。

## 工具环境

整条链我选了四件工具，分工如下：

| 工具 | 用途 | 版本/说明 |
| --- | --- | --- |
| demucs | 人声/鼓/贝斯/伴奏四轨分离，从带背景音乐的素材里提取干声 | 4.1.0，adefossez/demucs，MIT 许可 |
| piper | 本地离线中文语音合成 | piper-tts + zh_CN-huayan-medium 模型，OHF-Voice/piper1-gpl，GPL-3.0 |
| ffmpeg-normalize | EBU R128 响度标准化 | 1.43.0，slhck/ffmpeg-normalize，GPL-3.0 |
| ffmpeg（silenceremove） | 删静音的环节工具，位于合成与响度处理之间 | 系统 ffmpeg 8.1.2 自带滤镜，无需另装 |

选型逻辑很简单。demucs 是开源人声分离里用得最广的工具之一，四轨分离对我够用——我只要 vocals 那一轨，其余三轨直接扔。piper 是对比之后留下的：CPU 可跑、离线、无需 key、有中文 medium 模型。ffmpeg-normalize 是 EBU R128 标准化的命令行封装。ffmpeg 的 silenceremove 滤镜负责删静音，放在合成之后、响度标准化之前，顺序很关键，后面会讲为什么。

## 怎么做的

以下所有路径都用 `~/podcasts/demo/` 这类通用示例路径，你换成自己的即可。

### 第 0 步：环境准备

先建虚拟环境再装：

```bash
mkdir -p ~/podcasts/demo/ && cd ~/podcasts/demo/
python3 -m venv .venv
source .venv/bin/activate
```

无 GPU 的机器，先走 PyTorch CPU 专版 index 装 torch：

```bash
pip install torch torchaudio --index-url https://download.pytorch.org/whl/cpu
```

再装 demucs 和其余工具：

```bash
pip install demucs==4.1.0
pip install piper-tts
pip install ffmpeg-normalize==1.43.0
```

ffmpeg-normalize 依赖 ffmpeg，demucs 读 mp3 与第 3 步删静音也要靠它，系统里没装的话先装。模型文件统一放工作目录，不放 /tmp：

```bash
mkdir -p ~/podcasts/demo/models/
```

### 第 1 步：demucs 提干声

带背景音乐的素材先过 demucs，默认 htdemucs 模型做四轨分离：

```bash
demucs -n htdemucs ~/podcasts/demo/source.mp3 -o ~/podcasts/demo/separated/
```

跑完输出在 `separated/htdemucs/<曲目名>/` 下，四轨分别是 `vocals.wav`、`drums.wav`、`bass.wav`、`other.wav`。我要的就是 `vocals.wav` 这条干声轨，第 2 步末尾再与合成旁白混音。

小样实测：用 ffmpeg 生成一段 5 秒的双正弦混音当输入，CPU 上分离 13 秒跑完，四轨时长全部精确到 5.000000 秒，处理耗时约为音频时长的 2.6 倍（5 秒素材用 13 秒）。这个数字含模型加载等启动开销，长素材耗时未实测，不能直接外推。

如果你只需要人声/伴奏两轨，也可以用 `--two-stems=vocals`，不会更快，只是只留人声与伴奏两轨、省掉多余文件。

### 第 2 步：piper 离线合成中文配音

先下载模型。用 piper 自带的下载工具取 zh_CN-huayan-medium，放到 `~/podcasts/demo/models/` 下：

```bash
python3 -m piper.download_voices zh_CN-huayan-medium \
  --download-dir ~/podcasts/demo/models/
```

实测取回 `.onnx`（63,201,294 字节）与 `.onnx.json`。

合成命令本身极简，文本走标准输入：

```bash
echo "欢迎收听本期节目，今天我们聊一聊本地离线配音链。" | \
  piper --model ~/podcasts/demo/models/zh_CN-huayan-medium.onnx \
  --output_file ~/podcasts/demo/voice.wav
```

小样实测：一句中文合成出 132140 字节的 wav，时长 2.995374 秒（测试句原文未留存，未必是上例欢迎句）；piper 合成阶段全程离线、无需任何 key。

长文本建议按句切分、逐句合成再拼接：每句可单独重试、单独替换。拼接用 ffmpeg 的 concat 就行：

```bash
: > ~/podcasts/demo/list.txt
for f in ~/podcasts/demo/parts/*.wav; do
  echo "file '$f'" >> ~/podcasts/demo/list.txt
done
ffmpeg -f concat -safe 0 -i ~/podcasts/demo/list.txt -c copy \
  ~/podcasts/demo/voice_full.wav
```

注意：`>>` 重复运行会累积，跑前先清空 list.txt；通配符按字典序展开，part10 会排到 part2 前面，句号超 9 句时用 part01 这类零填充命名；逐句合成循环未给出。

混音：把干声与拼好的旁白混成一轨：

```bash
ffmpeg -i ~/podcasts/demo/separated/htdemucs/source/vocals.wav \
  -i ~/podcasts/demo/voice_full.wav \
  -filter_complex "[0:a][1:a]amix=inputs=2:duration=longest[a]" \
  -map "[a]" ~/podcasts/demo/mixed.wav
```

### 第 3 步：ffmpeg silenceremove 删静音

句与句之间往往有过长的停顿，这一步用 ffmpeg 自带的 silenceremove 滤镜清理：

```bash
ffmpeg -i ~/podcasts/demo/mixed.wav -af \
  "silenceremove=start_periods=1:start_threshold=-50dB:start_silence=0.3:stop_periods=-1:stop_threshold=-50dB:stop_silence=0.3" \
  ~/podcasts/demo/voice_cut.wav
```

小样实测：5 秒测试音（含 1.5 秒中段静音）跑完剩 3.82 秒。阈值先在小样上试，宁可少删，不可删到吞字。

注：tightcut（AndreaGiulianini/tightcut，面向视频）实测纯 WAV 只能 `--dry-run` 预览，真实剪辑在取视频帧率处报错；piper 合成输出本无口癖，本步只删静音。

链路顺序：silenceremove 删静音 → ffmpeg-normalize 统一响度，标准化放最后一环。

### 第 4 步：ffmpeg-normalize 统一到 -14 LUFS

最后一步，EBU R128 响度标准化到 -14 LUFS：

```bash
ffmpeg-normalize ~/podcasts/demo/voice_cut.wav \
  -o ~/podcasts/demo/final.wav -t -14
```

小样实测：5 秒测试音标准化到 -14 LUFS 目标，实测 -14.05 LUFS。到这里，`final.wav` 就是出厂件。

## 踩过的坑

### 坑一：PyTorch 默认装的是 GPU 版，缺 libcudart 跑不起来

现象：装完 demucs 跑分离，报错找不到 `libcudart` 之类的 CUDA 运行时库。我机器没有 GPU，pip 默认源装的 torch 带 CUDA 依赖，运行时找不到库就崩。

源文档的硬教训：PyPI 默认的 torch wheel 就是 GPU 版，无 GPU 的机器上运行时缺 libcudart，根本跑不起来。

解法：装 torch 必须走 PyTorch 官方的 CPU 专版 index：

```bash
pip install torch torchaudio --index-url https://download.pytorch.org/whl/cpu
```

先装 torch 再装 demucs，pip 见依赖满足就不会重复拉 GPU 版。全局环境里别的项目可能已装 GPU 版 torch，demucs 会直接复用。

### 坑二：大文件下载放 /tmp，tmpfs 塞满导致 curl 写失败

现象：下载 wheel 时，curl 下到一半报写入失败。一查 `df -h /tmp`，满了——这台机器的 /tmp 是 tmpfs，容量只有 512M，写到一半直接爆。

发现过程：curl 报错后查磁盘，才发现是 tmpfs 空间问题。

解法：大文件下载一律放工作目录，不放 /tmp：模型文件、wheel 缓存、中间音频产物全部落在 `~/podcasts/demo/` 下，tmpfs 重启即失，不适合放大文件。

### 坑三：piper 维护者存疑，Kokoro 观望不装

现象：piper 仓库 README 上挂着「寻找维护者」的告示，项目处于找人接手的状态。

原因与取舍：模型和工具本身能用，但后续 bug 修复、新模型适配、Python 新版本兼容都没人兜底。

Kokoro-FastAPI 与 piper 功能重叠，但需常驻服务进程，与我的纯命令行批处理不合，最后决定：piper 用着，Kokoro 观望，暂不装。

解法：当前选 piper，同时对冲风险——计划把模型文件本地留档；持续观察维护状态，一旦 piper 明确停摆，再评估 Kokoro 是否顶上。README 那句「寻找维护者」我当作黄色预警处理，不恐慌，但不无视。

### 坑四：ffmpeg-normalize 线性模式回落动态模式，WARNING 吓人但无害

现象：跑 ffmpeg-normalize 时终端跳出一行 WARNING，说线性模式无法满足目标，回落到动态模式。

原因：ffmpeg-normalize 默认尝试线性增益（整体乘一个系数），但线性模式有天花板——当线性增益会把真峰顶到目标上限之上，或输入响度范围超过目标时，它就自动回落到动态模式。回落是设计内的行为，不是错误。

解法：实测验证。我的小样实测里，5 秒测试音标准化到 -14 LUFS 目标，实测 -14.05 LUFS——WARNING 出现了，结果照样达标。

### 坑五：响度目标为什么定死 -14 LUFS

这节是设计决策：响度目标不定死，批次之间就会漂。配音要拼接、成批出厂，响度必须有一个锚。所以直接定死 -14 LUFS（本文目标，作者设定），写进脚本参数；小样实测 -14.05 LUFS，偏差在可接受范围。

## 注意事项

动手前，把这几条过一遍：

- **先确认机器有无 GPU。** 无 GPU 必须 `--index-url https://download.pytorch.org/whl/cpu` 装 CPU 版 torch，别信 PyPI 默认源。
- **先确认磁盘空间。** demucs 首次运行要下模型，加上 torch 本体和中间产物，余量以 `df -h` 为准。
- **模型文件放工作目录，绝不放 /tmp。** tmpfs 只有 512M 且重启即失，下载前先 `df -h` 看一眼。
- **合成前先单句试听敏感词。** 本地链没有云端审核，理论上什么词都照读，未逐词实测——这是双刃剑。正式批量合成前，把可能敏感的词单独合成一句试听，确认发音没问题再跑全量。
- **用独立虚拟环境。** 避免全局环境里已有的 GPU 版 torch 被 demucs 复用。
- **先跑小样。** 每个环节先用几秒测试素材跑通、拿到实测数字。
- **删静音宁保守勿激进。** silenceremove 的阈值先在小样上试，宁可少删，不可删到吞字。
- **链路顺序别乱。** demucs → piper → 混音 → silenceremove → ffmpeg-normalize，响度标准化永远是最后一环。

## 复盘

做对的三件事：

**第一，先小样再上量。** 我没有一上来就拿长素材跑，而是 5 秒混音测 demucs、单句中文测 piper、5 秒测试音测 ffmpeg-normalize。每个环节都有实测数字（13 秒、132140 字节、-14.05 LUFS），出问题能立刻定位。这套"小样先行"的做法迁移到任何多工具链路都成立。

**第二，把安装顺序当作设计问题。** torch 先于 demucs 装、CPU 专版 index 先于一切装——安装顺序本身就是配置的一部分。

**第三，选型时把“维护状态”纳入评估。** piper 的「寻找维护者」告示和 Kokoro 的观望决策说明：选型不只比功能表，工具的活性一样重要。我的做法是主选 + 明确替补 + 风险信号清单。

给后来人的建议：搭本地链前先问自己两个问题——素材量级 CPU 推理扛不扛得住（我这边 5 秒素材用 13 秒，长素材耗时未实测）；对合成质量的上限要求有多高（本地离线 TTS 的自然度与顶级云端有差距，配音、草稿、批量粗加工够用，广播级音色要掂量）。想清楚再动手，能省一半返工。

## 总结

- 离线链的价值不在快，而在每一环都攥在自己手里：安装和取模型之后，推理阶段无网、无 key、无审核；单句合成未见云端那种死寂，一致性未实测。
- 安装文档的前提条件比命令本身更重要，CPU 专版 index 是整条链能不能在无 GPU 机器上跑起来的分水岭。
- tmpfs 不是下载目录，512M 的 /tmp 写满即报错，大文件落工作目录。
- 选型要评估维护状态，主选工具挂「寻找维护者」告示时，备好替补。
- 链路里每个环节都值得一个小样：几秒测试素材加一个实测数字，胜过十次“应该没问题”。

---

以上，全文完。

最后认识一下，我是 Liyu，一名 AI 实践爱好者，会不定期记录我的学习过程，期待你的关注和分享。