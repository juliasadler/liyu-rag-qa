---
title: 微信公众号长图文存不下来？CDP 抓取法：懒加载补全 + page.pdf 一次全齐
date: 2026-11-28
desc: 2026-11-13 第一手实测：图多的微信公众号长文用浏览器保存 PDF 会报结果过大或缺图，改走 CDP 连浏览器、滚动触发懒加载、强制换图源、等图片加载完再用 page.pdf 存整页，5 篇全部一次存全。
summary: 实战复盘
cover: /img/posts/wechat-article-cdp-fetch/cover.webp
why: 选题库 6.63 分条目；双队列已空自动续写，高分库存保护降格取 6.5 档最高分。
---

这篇文章记录 2026-11-13 一次真实的保存失败和解法：一篇带 16 张截图的微信公众号长文，用浏览器自带的保存为 PDF 连续 4 次报结果过大，存出来的版本只有 1 张图。最后改走 CDP 连上浏览器，先把懒加载的图片全部触发加载，再用 page.pdf 存整页，16 张图一次全齐。读完你能拿到完整的抓取脚本思路、图片数核对方法，以及清洗重排时容易翻车的三个细节。

## 为什么做这个

我需要把微信公众号上的长图文存成可检索的 PDF，存进自己的知识库，后续要能全文搜索、能按图回看。短文章用浏览器保存为 PDF 没问题，问题出在图多的长文上：

- 一篇 16 张截图的长文，保存为 PDF 连续 4 次报 ResultTooLarge，没有生成任何文件；换页面尺寸、回顶部重试都失败。
- 图片没加载全时反而能存出来，但只有 1 张图，后面的图全是空白占位。
- 另一篇长文，浏览器保存版只有 8 张图，滚动到后半段才发现“后续”部分的图没加载，存出来的 PDF 缺了一截。

根源有两个。第一，浏览器保存 PDF 走的是任务传输通道，整页渲染结果太大就被截断。第二，微信文章的图片是懒加载的，没滚到的位置图片根本没请求，保存时自然缺图。两个问题都不在文章本身，而在保存方式上，所以解法也明确：换一条能直接写文件的通道存整页，并且在存之前先把所有图片真正加载完。

## 工具环境

| 工具 | 用途 | 说明 |
| --- | --- | --- |
| Chromium（带远程调试端口） | 打开文章、执行页面脚本、存整页 PDF | 以 --remote-debugging-port=9222 启动，CDP 连接 |
| Playwright（Python） | 用 connect_over_cdp 连浏览器并驱动页面 | 连 http://127.0.0.1:9222，只用现成上下文 |
| pdfimages（poppler 工具） | 数 PDF 里的图片、提取图片做去重 | 图片数以提取后 MD5 去重为准 |
| pdftotext（poppler 工具） | 提取整页 PDF 的文字层 | 清洗重排的输入 |
| weasyprint（Python） | 清洗正文后重新排版成干净 PDF | 正文必须是真文字层，可搜索复制 |

浏览器跑在内网另一台主机上，通过 SSH 隧道把调试端口转发到本地，脚本在浏览器所在主机上执行，PDF 再传回本地。隧道按需建连、用完即断，复用已有连接，不为一次抓取单独开新通道。

## 怎么做的

### 连上浏览器，先判验证再抓取

脚本用 Playwright 的 connect_over_cdp 连上已运行的 Chromium，只用现有上下文新建标签页，不新建浏览器上下文，不关别人的页面，结束时只断开连接不杀进程。打开文章后先等页面稳定，再读正文前 200 字：如果出现“环境异常”或“完成验证后即可继续访问”，说明触发了人机验证，脚本立即停下报错，不硬闯、不反复重试，验证由人工在浏览器里完成后再跑。

```python
from playwright.sync_api import sync_playwright

CDP = "http://127.0.0.1:9222"

with sync_playwright() as p:
    browser = p.chromium.connect_over_cdp(CDP)
    ctx = browser.contexts[0]
    page = ctx.new_page()
    page.goto(URL, wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(5000)
    head = page.evaluate("() => document.body.innerText.slice(0, 200)")
    if "环境异常" in head or "完成验证后即可继续访问" in head:
        raise SystemExit("captcha: 需要人工过验证，停下不硬试")
```

### 滚动触发懒加载，再强制换图源

懒加载图片只有滚到附近才加载，所以先缓慢滚到底：每步滚 0.8 倍视口高，停 1.2 秒，滚完检查页面高度有没有继续变长，高度不变再多滚一次复查确认到底。滚完之后还有一层保险：把所有带 data-src 的图片的 src 强制换成 data-src 的值。微信文章的图片真实地址放在 data-src 里，src 可能是占位图，强制替换能保证没滚到的图也被请求。

```python
# 1. 缓慢滚动到底，触发懒加载
for _ in range(80):
    h = page.evaluate("() => document.body.scrollHeight")
    page.evaluate("() => window.scrollBy(0, window.innerHeight * 0.8)")
    page.wait_for_timeout(1200)
    h2 = page.evaluate("() => document.body.scrollHeight")
    if h2 == h:
        page.evaluate("() => window.scrollBy(0, window.innerHeight)")
        page.wait_for_timeout(1500)
        if page.evaluate("() => document.body.scrollHeight") == h2:
            break

# 2. 强制把所有 data-src 换成 src
page.evaluate("""() => {
    document.querySelectorAll('img[data-src]').forEach(img => {
        if (!img.src || img.src.startsWith('data:')) {
            img.src = img.getAttribute('data-src');
        }
    });
}""")
```

### 轮询等图片加载完，再存整页

换完图源不能立刻存，要轮询等全部图片加载完成：脚本里设为每 2 秒查一次，数 complete 且 naturalWidth 大于 0 的图片，最多等 60 秒。全部加载完后，再从头滚到底、再滚回顶部，确保每张图都渲染过，最后用 page.pdf 直接存整页。page.pdf 是把 PDF 写到浏览器所在主机的文件系统，不走浏览器任务的传输通道，没有结果大小限制，这是它能解决 ResultTooLarge 的根本原因。

```python
# 3. 轮询等全部图片加载完成（最多 60 秒）
for _ in range(30):
    st = page.evaluate("""() => {
        const all = Array.from(document.querySelectorAll('img'));
        const loaded = all.filter(i => i.complete && i.naturalWidth > 0).length;
        const big = all.filter(i => i.complete && i.naturalWidth >= 300).length;
        return {total: all.length, loaded: loaded, big: big};
    }""")
    if st["loaded"] == st["total"] and st["total"] > 0:
        break
    page.wait_for_timeout(2000)

# 4. 再从头滚一遍确保渲染，然后存整页
page.evaluate("() => window.scrollTo(0, 0)")
page.wait_for_timeout(1500)
page.evaluate("() => window.scrollTo(0, document.body.scrollHeight)")
page.wait_for_timeout(1500)
page.evaluate("() => window.scrollTo(0, 0)")
page.wait_for_timeout(1500)
page.pdf(path=OUT, format="A4", print_background=True)
```

2026-11-13 用这套流程实测 5 篇：3 篇纯文字文章直接存全；一篇 13 张图的长文，浏览器保存版只有 8 张，CDP 版把“后续”部分的图补全到 13 张；一篇 16 张截图的长文，浏览器保存连续 4 次失败只有 1 张，CDP 版 16 张全齐。5 篇全部经 CDP 抓取成功，后续走同一套清洗重排流程入库。

### 清洗重排成干净 PDF

整页 PDF 里混着导航栏、推荐阅读等杂物，直接存知识库读起来断断续续，所以还要本地清洗重排：pdftotext 提取文字层，正则去掉开头导航和结尾推荐，保留标题、作者、发布时间和正文各章节，再用 weasyprint 按 A4 重新排版，图片按正文位置插入。排版后用 pdftotext 回验，确认正文是可选中、可复制、可全文搜索的真文字层，不是纯图片式 PDF。文末截到“以上，全文完”那句话结束，不多带后面的字。

```bash
pdftotext 整页.pdf 原始.txt
pdfimages -list 整页.pdf
```

## 踩过的坑

### 坑一：保存为 PDF 报 ResultTooLarge

现象：16 张图的长文连续 4 次报结果过大，未生成任何文件；换页面尺寸、回顶部重试均失败。图片全加载后结果太大，图片没加载全时反而能存出来，但只有 1 张图。原因是浏览器保存走任务传输通道，整页渲染结果超过通道上限就被拒。解法是改走 CDP 的 page.pdf 直接写文件，绕开传输通道，没有大小限制。验证方法：同一篇文章，浏览器保存 4 次失败，CDP 版一次成功，16 张图全齐。

### 坑二：浏览器自报的图片数不可信

现象：浏览器统计的图片总数和正文大图数对不上，多出来好几张。原因是它把头像、表情、公益区小图也计数，pdfimages -list 数的是图片摆放次数，同一张图跨页出现会被数两次。解法是图片数以 pdfimages 提取文件后按 MD5 去重为准，独立图才是正文大图数。验证方法：提取全部图片算 MD5 去重，得到的独立图数与逐张目检正文对得上。

### 坑三：重排时的三个细节

现象一：同一张图在两页各出现一半。解法是取首次出现页，只插一次。现象二：pdftotext 分页出现空页。空页是纯图片页，不是缺文，不能误删。现象三：干净 PDF 末尾多带了一个字。实测中一篇纯文字文章截取时多带了下一个标题的第一个字，原因是截断点没卡准。解法是末尾用正则匹配“以上，全文完”加标点后截断，截完回读文末确认干净。

### 坑四：微信正文页触发环境异常验证

现象：文章页显示“环境异常”，需要滑块验证。解法是不绕过、不硬闯：脚本检测到验证文案立即停下报错，人工在同一浏览器会话里完成验证后，验证态共享，后续文章可直接访问。第一次没过就停下，不循环重试，避免把正常访问试成异常访问。

## 注意事项

- 只对长图文、图多的文章用 CDP 法；短文章、可能要过验证的，仍走普通浏览器流程，成本更低。
- CDP 连接只用现有上下文和现成标签页，不新建上下文，不关别人的页面，断开时只断连接不杀浏览器进程。
- 图片数永远以提取后 MD5 去重为准，不信浏览器自报数，也不信摆放次数。
- 干净 PDF 必须是真文字层，生成后用 pdftotext 回验可提取；纯图片式 PDF 后续没法全文搜索，等于白存。
- 脚本和依赖要固定下来：抓取脚本放固定目录，Python 依赖进持久虚拟环境，开工前先自检修复，避免每次临时装环境、路径满天飞。

## 复盘

### 做对的事

先分清问题在哪一层。保存失败看起来是文章太长，其实是传输通道有上限加懒加载没触发，两个问题都不在文章本身。分清之后，解法自然分成两半：换通道存整页，存之前先把图加载完。

验证要有可计数的结果。图片有没有存全，不靠肉眼翻 PDF，靠 pdfimages 提取加 MD5 去重数独立图；文字层有没有，靠 pdftotext 回验。这些数字让“存全了”可核对。

遇到验证就停。脚本检测到环境异常立即退出，人工过一次验证后同一会话共享验证态，比自动硬试安全，也比反复重试快。

### 给后来人的建议

- 浏览器保存 PDF 失败先看报错：结果过大是通道问题，换 CDP 直写文件；缺图是懒加载问题，先滚动加换图源再存。
- 滚动要慢：每步 0.8 倍视口、停 1.2 秒，滚太快懒加载来不及触发，高度不变还要多滚一次复查确认到底。
- 强制换图源是保险，不是替代：先滚动触发，再把 data-src 换成 src，两步都做才稳。
- 存完别急着入库：先数图、再验文字层、再看文末截断，三步都过再清洗重排。

## 总结

1. 长图文保存失败多半是通道上限加懒加载没触发，不是文章本身的问题。
2. CDP 的 page.pdf 直写文件绕开传输通道，滚动加换图源再等加载完，图才能一次全齐。
3. 图片数以提取后 MD5 去重为准，浏览器自报数和摆放次数都不可信。
4. 干净 PDF 必须是真文字层，生成后回验可搜索，文末截断卡准结束句。
5. 遇到环境异常验证立即停下人工处理，不硬试、不循环重试。

---
以上，全文完。

最后认识一下，我是 Liyu，一名 AI 实践爱好者，会不定期记录我的学习过程，期待你的关注和分享。
