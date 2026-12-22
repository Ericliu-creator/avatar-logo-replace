# 更新记录

## v0.2.3

- 新增可选的动态硬徽章替换：手动引导搜索范围和可见状态，使用原徽章轮廓做透视合成；侧边只替换底色，隐藏或不明确的帧保留原画面。附本地标注工具。
- 新模式验证原始 CFR/VFR 画面时间戳和原声音频包；新增可复跑的合成运动、侧边、遮挡和同色干扰测试。旧手动和衣料追踪模式保留。
- Add opt-in guided contour tracking for an existing rigid badge, explicit edge/hidden states, ambiguity-aware fallback, and verified source video timing and audio preservation. The mode includes a local anchor annotator and synthetic tests.

## v0.2.2

- 修复高分辨率 Logo 在缩小并做透视贴合时出现的条纹和摩尔纹：先按照实际缩小程度做抗锯齿预滤波，再贴合到画面。透明边缘不会混入不可见颜色；四角坐标、自动跟踪、遮挡规则和音轨复制不变。
- Reduce moiré and striping when a detailed master logo is projected onto a much smaller patch. Prefilter premultiplied pixels before the perspective transform; preserve the existing corner coordinates, tracking, occlusion, and audio-copy workflow.
- Add CLI regression tests for opaque fine detail and transparent edges.

## v0.2.1

- Optional anchor-distance guard for tracking, with error/hide fallback and a motion regression.
- Authorized, muted Yunmeng before/after crop documents the compositing result.


## v0.2.0
- 新增可选的衣料跟踪：移动时可在关键帧之间自动跟随，手动四角优先。
- 支持前景遮挡多边形与整段不贴，避免 Logo 盖到手或平板上。
- 跟踪不可靠时默认停下提示补标，可选保留原来的对应帧；新增逐帧报告和移动／遮挡回归测试。
- 保留 v0.1 的手动模式及原声复制行为。

## v0.1.0
- 离线 RGBA 图稿透视贴合与旧标遮盖。
- 四点关键帧、静态与 CFR 视频导出、原音轨校验。
- 本地四角标注页，虚构对比样片与测试。
