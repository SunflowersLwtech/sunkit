# show-me 工具参考（只留 show-me 增量）

SKILL.md 管「图上放什么、正文写多少」；这里是导出与验收时的工具坑。
**foldrender 命令语义（publish / read / edit / share / canvas / new、可见性、更新同一链接、
退出码）以 `foldrender-artifacts` SKILL.md 与 `foldrender help <命令>` 为准，本文件不复述——复述就会漂。**

## A. PNG 导出是一条独立的依赖链，画得出来不代表导得出去

断的通常只是其中一环，不是整个能力。三环各自验：

1. **哪个解释器有 playwright**（常常不是 `python3` 而是 conda 那个）。
2. **这个 playwright 要的 chromium build 在不在**：「没装」和「版本对不上」报的是同一句
   `playwright install`，照字面跑只会再下一份、不解决后者。
3. **浏览器从哪来**：系统 Chrome 可能已卸载（`launch(channel="chrome")` 报
   `Chromium distribution 'chrome' is not found`）；playwright 缓存里现成的 headless shell
   往往能用——把 `executable_path` 指向它（见 C 节），只改这一处。

**第四环兜底：playwright 全断或挂住时直接调 headless shell 二进制**（它也会不报错地永远挂在
launch/goto 上——截图步骤一律套超时，如 `perl -e 'alarm 90; exec @ARGV' …`，超时即改走这一环，
别重试同一条）。没有 playwright 也能量几何：往页面副本注入脚本把测量结果写进 `<pre>`，
再 `--dump-dom --virtual-time-budget=8000` 取回。

判据不是「本机导不了 PNG」，是**逐环验到底哪一环断**；别把 HTML 当 PNG 交。
只截 `<svg>`：`page.locator('svg').screenshot(path=...)`（整页截图会把页头页脚一起带进 PNG）。
导完查一次 `document.fonts` 里 `status==='loaded'` 的条目（见 B 节）。

## B. 简体中文标签的字体默认不随文件走

diagram-design 的字体链接带了 Noto TC / KR，**唯独没带 SC**——照默认产出的 HTML / SVG
到了读者那端，用他本地装了什么就是什么。两条出路，按落点选：

- 把 `Noto Sans SC` / `Noto Serif SC` **补进那个 Google Fonts 链接**（不是只往 `font-family`
  里加本地字体名）。代价：**读者那端要能连外网**。
- 交 **PNG**：字形已经栅格化进像素，不依赖读者的字体，也不依赖网络。

补完链接要验它**真的加载了**：`gates/fontload.py <页>.html --allow-network` 读 `document.fonts` 里 `status==='loaded'`
的条目。**别用 `document.fonts.check()`**——它对一个根本不存在的字族同样返回 `true`
（能回退渲染就算通过），而对已加载的字重可能返回 `false`：两个方向都骗你。

**读者在国内（或本机走 TUN 代理）时，Google Fonts 链接要整个删掉，不是补字重。**
`fonts.googleapis.com` 会挂住：`page.goto(..., wait_until="load")` 30 秒超时、一个字节都不出，
读者那端是首屏被阻塞；而系统 CJK 字体栈（`PingFang SC` / `微软雅黑` / `Source Han`）
在中文设备上本就齐全；验收时跑 `gates/fontload.py <页>.html --system-fonts`。判据是**读者在哪张网上**（要发到微信/发给国内同事 → 系统字体栈），
不是「有没有 SC 字重」。截图与验证脚本一律 `wait_until="domcontentloaded"` + 显式等待，
否则一个挂住的外链就把整条导出链读成「页面打不开」。

## C. headless shell：位置、参数、注入测量

- macOS：`~/Library/Caches/ms-playwright/chromium_headless_shell-*/chrome-headless-shell-mac-arm64/chrome-headless-shell`
  （取版本号最大的一份）；Linux：`~/.cache/ms-playwright/chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell`。
- **直接跑任何 Chromium 系二进制都要带 `--use-mock-keychain --password-store=basic`**：
  不带的话它去读登录钥匙串里的「Chromium Safe Storage」，每启动一次就在用户屏幕上弹一次
  钥匙串窗口。Playwright 的 `launch()` 自己会加，所以走 Playwright 不弹。
- 截图：`chrome-headless-shell --use-mock-keychain --password-store=basic --screenshot=out.png
  --window-size=<W>,<H> --force-device-scale-factor=2 --hide-scrollbars file://<abs>`。
- 量几何：注入脚本用 **`getBoundingClientRect()` 映射回 viewBox 坐标**查越界——
  **别用 `getBBox()`，它不含元素自身的 `transform`**，旋转的 Y 轴标题会被误报越界几十像素。
  `--dump-dom --virtual-time-budget=8000` 取回。要裁图时注入 CSS 每次只显示一张图，各截一次。
- 模型说「文字压着色带」时先用像素采样裁决：纸面、带内、注解框内各取一点，
  框内像素若等于纸面色（而非带的色）就是误报，别照着改版式。
- 别随手加 `--no-sandbox`：自带脚本保留浏览器沙箱，只有 Linux 上沙箱起不来（容器、root）时才自动去掉，并打印提醒。
- 自带的 `geometry.py --render`、`fontload.py`、`export-png.py` 会运行页面脚本；页面发起的外部请求默认拦掉，
  要放行加 `--allow-network`。拦掉了什么会写在输出里。

## D. 导出 PNG / SVG 只带 `<svg>` 那一块

页头、summary cards、页脚全部按设计丢掉。于是「注解写进 summary cards → 导 PNG 发出去」
= 注解凭空消失，而图看起来完好无损。**交 PNG 时 summary cards 不是落点**：
要么压进那 2 条 callout，要么跟在图外的正文里一起发。

## E. 图例增量：预测带 / 置信区间

参考里没有「预测带/置信区间」图例原语。一张图里出现两条颜色不同的区间带时，
单色块图例会读成「只有一个带」；要给**双色拼接色块 + 括号写明归属**
（如「预测区间（DRAM / NAND）」，左右半色与序列同序）。端点数值标签压在浅色带上时加遮罩板。

## F. 门禁的假绿与阳性对照（geometry.py 已修，判读时仍要知道）

上游 verify-geometry.py 的绿有几种是空的，自有 gates/geometry.py 已针对性修掉：

- **CJK 遮罩窗口**：上游把遮罩板判据写死成高 8–14px，而 CJK 12px 字的遮罩板是 16px——
  中文图里一个遮罩都检不到。自有脚本默认窗口抬到 24px（`--mask-max-h` 可覆盖）。
- **z-order**：上游只拿遮罩比声明在它之后的节点；标签统统画在最后是正确构造，比较次数为零。
  自有脚本显式报告比较次数，0 次输出 RULE NOT APPLICABLE，不是绿。
- **图表型无适用对象**：上游只把 w≥60、h≥40 的 rect 当节点，数据图表里没有——0 findings
  是「无适用对象」。自有脚本输出 NO APPLICABLE OBJECTS，要求 `--render` 或人工量。
- **多图整页跑**：上游把一个文件当一张画布，跨图坐标相撞的假红。自有脚本按 `<svg>` 拆分逐图跑。
- **它从不看的三类**：贴边文字（text-anchor=end 溢出 1–2px，只有渲染测量看得见）、
  遮罩 vs 连接线（标签和线至少留 6px）、SVG 折叠连续空白
  （排代码不加 `xml:space="preserve"`，缩进和 diff 前缀全塌）。自有脚本：前两类有检查
  （--render / 遮罩-连接线），第三类报 warning。

**做阳性对照时，变异必须跨在节点边缘上，且遮罩要声明在节点之前**；整块落在节点内部的遮罩
是合法徽章、按设计被跳过。双向都验过才算数（变异体 1 finding / exit 1，原图 0 findings / exit 0），
且**判红绿读那行报错正文**——传错参数抛异常同样退 1。

**所以别把任何脚本的绿当成『几何已验证』报出去**；能抓到标签压线、文字溢出、
引线穿过自己文字的，只有渲染出来看的那一眼。