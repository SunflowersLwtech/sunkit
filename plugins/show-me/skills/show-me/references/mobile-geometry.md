# 手机几何（画布 ≤540 / svg min-width:460 / 横滑提示行）

手机读者（默认交付对象之一）的硬规则，来自 2026-10-19 的对比实验（刘维经秘书定，
实测记录见 local-overlay.md，若存在）：

- **画布宽 ≤540**（viewBox 宽度）。
- **`<svg>` 设 `min-width:460px`**，同时设 `max-width`（电脑宽屏会把 540 宽的图放大 2.3 倍，
  1280 宽时 12px 字变 31px）。
- 外层包 `<div style="overflow-x:auto">`：**不加就变成整页横向滚动**。
- **图下加一行「← 左右滑动查看 →」**，不能省——否则读者以为右边被裁了。
- **`@media` 宽屏藏提示行**：放得下时外层不滚，提示行就是错的（对比实验里无规则那一臂的教训）。

为什么是 460：只写 `width:100%` 时图跟着缩到屏宽——390 宽的手机上 540 宽的画布只剩 358px
（0.66 倍，12px 标签剩约 8px）；`min-width:460px` 把它钉在 0.85 倍（约 10px），多出的部分靠横滑。

实测（chrome-headless-shell `--window-size=390,800 --dump-dom`）：页面 scrollWidth 390、
外层 358/460；去掉 `min-width` 时 svg 358px；去掉外层 `overflow-x` 时页面 scrollWidth 476。

模板：

```html
<div style="overflow-x:auto">
  <svg viewBox="0 0 540 H" style="width:100%;min-width:460px;max-width:540px" role="img" aria-labelledby="…">…</svg>
</div>
<p class="swipe-hint">← 左右滑动查看 →</p>
<style>@media (min-width:600px){.swipe-hint{display:none}}</style>
```

CJK 标签 12px 起（8px 的 mono 副标签只放拉丁串）。译完标签重跑一次几何门禁——
中文字宽和拉丁完全不同。