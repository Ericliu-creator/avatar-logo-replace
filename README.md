# 数字人服装 Logo 精准替换

Offline tool to replace garbled clothing logos in AI avatar videos with original artwork. **v0.2.1**

AI 能生成人和衣服，却常把胸前的 Logo 画成乱码。本工具只在标注的服装区域覆盖旧标，按关键帧把标准 PNG 透视贴回去；不重绘人物、不重新配音、全程本地处理。

![使用虚构品牌的替换对比](demo/preview/before-after.png)

[6 秒前后对比](demo/preview/before-after.mp4) · [版本路线](ROADMAP.md) · [如何贡献](CONTRIBUTING.md)

## 试跑

需要 Python 3.10+、FFmpeg/ffprobe（包含 libx264）。

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python demo/make_demo.py
python avatar_logo.py render demo/generated/original.mp4 demo/generated/correct-logo.png demo/generated/track.json demo/generated/replaced.mp4
python -m unittest discover -s tests -v
```

## 换成自己的视频

1. 准备恒定帧率 SDR 的 MP4/MOV，以及从原始商标图稿导出的 RGBA PNG。留适当透明边距，不强行压扁图形。
2. 用 `python avatar_logo.py frame input.mp4 0 ref-0.png` 提取第一帧；把 `0` 换成相应帧号可提取其他帧。
3. 浏览器本地打开 `标四角.html`，导入各帧，按左上、右上、右下、左下点选四角并保存。首尾都标，转身或位置变化较大处加点。导出 `track.json`。
4. 执行 `python avatar_logo.py render input.mp4 correct-logo.png track.json output.mp4`。不会覆盖已有文件。静图可输入 PNG/JPEG、输出 PNG，轨迹只留第 0 帧。

```json
{"width":1920,"height":1080,"patch":"#E9E6E2","keyframes":[{"frame":0,"quad":[[980,520],[1130,522],[1128,610],[979,608]]},{"frame":40,"quad":[[966,530],[1118,525],[1120,613],[968,619]]}]}
```

- `patch` 可为纯色或与 JSON 同目录的透明布料补片 PNG。省略就只贴新图；新图有透明空隙时，旧字可能露出，需单独补底。
- 四角按图像原始像素定义，帧号从 0 开始。关键帧之间线性插值，首尾以外沿用最近标注。跨镜头请拆开处理。
- 第三方图稿不会发送到服务。面料折叠、半透明遮挡仍需要人工核查。变帧率、HDR、旋转标记不支持。视频会重编码，合成区域外不重绘但不承诺压缩后像素完全相同；支持的原始音轨直接复制并校验。不适用时明确报错。

## v0.2：位移跟踪与前景遮挡

[5 秒对比：衣料位移与前景遮挡](demo/preview/motion-v0.2.mp4)

普通四角插值适合短而平稳的镜头；人物明显横移或转身时，勾选「在视频中自动跟踪衣料」：

```sh
python -m pip install -r requirements-tracking.txt
python avatar_logo.py render input.mp4 official-logo.png track.json output.mp4 --report track-report.json
```

- 仍然在确定徽章位置的帧上标四角。工具在锚点之间跟踪衣料纹理；你补标的四角优先。建议在转身前后各补一帧。完全白平料、剧烈形变、反光、快切可能无法追踪。发现跟丢，默认停止并报帧号；也可选择该帧不贴而保留原画面，原错标可能随之露出。不要跨剪辑强跟。
- 手、头发或平板挡住徽章：把标注模式切到「前景遮挡」，设置起止帧并沿遮挡物边缘标点。区间内多帧用相同顶点数量和顺序；边界上先把前景遮住。工具保留遮挡范围内的原画面，Logo 不会盖到手上。整枚徽章看不见时，直接添加该区间「不贴」。
- 这不是自动抠手或衣褶跟踪。它是短镜头的半自动校正，先看试片再用于成片。横移和遮挡是两件事：跟踪负责位置，遮挡负责谁在前面。
- `--report` 写逐帧四角、状态（含 `tracking_failed` 或 `hidden`），不覆盖已有输出和报告。旧 `track.json` 不用改，也不用装 OpenCV；只有勾选跟踪才需要可选依赖。

可选 JSON（和原来的 `width`、`height`、`keyframes` 并列）：

```json
{
  "tracking": {"method": "lk", "failure": "error"},
  "occlusions": [{"start": 20, "end": 24, "keyframes": [
    {"frame": 20, "polygon": [[50,30],[92,26],[100,67],[52,68]]},
    {"frame": 24, "polygon": [[78,33],[124,28],[129,69],[82,74]]}
  ]}],
  "hidden_intervals": [[25, 28]]
}
```

测试（只用合成画面，输出写入新目录）：`python qa/regress.py avatar_logo.py /tmp/logo-regression-新目录`。

代码采用 [MIT](LICENSE)。演示来自脚本合成，只用原创虚构品牌和人物。


## 云梦实拍式数字人对比 / Yunmeng avatar comparison

[![左：生成的乱码徽章；右：标准 Logo 替换](demo/yunmeng-before-after.jpg)](demo/yunmeng-before-after.mp4)

[播放 2.5 秒无声对比 / Play the 2.5-second silent comparison](demo/yunmeng-before-after.mp4)。
同时间一比一裁切，左为原视频，右为已有的标准徽章合成。它展示替换效果，不作为 v0.2.1 跟踪精度或遮挡能力的量化证明。合成可重复回归见 [QA](qa/README.md) 和 [锚点距离断言](qa/regress.py)。

## 小 Logo 的缩放条纹 / Striping on small logos

v0.2.2 默认抑制高分辨率 Logo 缩小贴合时的采样条纹和摩尔纹，不需要改四角或选项。它只对确实在缩小的图稿方向做预滤波，不模糊底片，也不能恢复目标尺寸容纳不下的细字，或消除源视频已编码进去的条纹。

v0.2.2 automatically reduces resampling artifacts when detailed logo art is scaled down. No track changes or new flags are needed. It does not blur the underlying image, recover detail below the output resolution, or remove patterns already baked into the source video.

## 限制离锚点的跟踪距离 / Limit the distance from anchors

可选设置，例如在已有跟踪对象中增加
`"tracking": {"method": "lk", "max_anchor_gap": 12, "failure": "hide"}`。
12 帧在 30 fps 下为 0.4 秒。手工关键帧仍按标注贴合；每个非锚点仅接受**确实跟踪到该帧**的路径，且至少有一条路径离起点锚帧不超过上限。超限进入原有失败策略：默认 `error` 停止且不写成片，`hide` 不在该帧覆盖徽章，在报告中记 `tracking_failed`。省略上限保持旧行为。这不是对新素材稳定性的保证；遇到转身、遮挡或切镜仍需在边界补人工锚点或做遮挡标注。

Set `tracking.max_anchor_gap` to limit the frame distance from an anchor with a successful tracking path. Manual anchors are exact; out-of-range frames follow the existing error/hide policy and are never painted in hide mode. This is an opt-in drift guard, not a guarantee on unseen footage.

## Experimental cloth-local tracking / 实验：同一片衣料跟踪

For a visibly textured, approximately planar lapel, opt into `tracking.method: "cloth_lk"`. In **each** existing keyframe, add a clockwise `cloth_quad` (TL, TR, BR, BL) around a stable patch of the **same garment panel**, with the existing badge `quad` fully inside it. Use recognizable features bracketing the badge. Do not include skin, the opposite lapel, the background or moving layers. The four badge corners still determine the exact placement on manual keyframes. The current visual annotator does not yet export `cloth_quad`; edit the track JSON.

```json
{
  "width": 1920, "height": 1080,
  "tracking": {"method": "cloth_lk", "max_anchor_gap": 12, "failure": "error"},
  "keyframes": [
    {"frame": 0,
     "quad": [[980,520],[1030,523],[1029,545],[979,542]],
     "cloth_quad": [[930,465],[1084,469],[1068,614],[917,602]]}
  ]
}
```

Run a diagnostic before rendering, even when the production policy is strict:

```sh
python avatar_logo.py plan input.mp4 logo.png track.json track-plan.json
```

The plan contains status counts and per-frame quads; it creates no video. Frames rejected by tracking are distinct from explicitly hidden ones. Cloth tracking uses a native-resolution crop and matches the same reference features between anchors, checks them in both directions, and rejects inconsistent geometry. It does not propagate through a hidden span; add an anchor after the fabric is visible again. Keep existing `lk` / manual mode for legacy tracks. Use `failure: "error"` for production rather than letting missing badges blink.

**Experimental, not a white-fabric fix:** a smooth affine synthetic turn passes, but on a private low-texture jacket with a harder turn this approach still rejects substantial portions and is not suitable for production. Side folds, single visible edges and near-profile views may not have enough independent material detail. More generic badge anchors or a looser threshold do not certify alignment. Verify between-anchor motion at playback speed. VFR is still unsupported; never overwrite the original with a proxy.

### One-landmark diagnostics (experimental)

When the cloth is otherwise featureless but contains one visible buttonhole or seam junction, first test that point instead of asking a multi-point tracker to infer an entire fabric plane. Supply the same landmark at a few visible frames:

```json
{
  "width": 1920, "height": 1080,
  "anchors": [
    {"frame": 0, "xy": [1020, 497], "patch_radius": [9, 6]},
    {"frame": 24, "xy": [1008, 510], "patch_radius": [9, 6]}
  ],
  "search_radius": [38, 47],
  "hidden_intervals": []
}
```

```sh
python landmark_ncc.py input.mp4 landmark-spec.json landmark-plan.json
```

This uses a native-resolution crop, local contrast normalization and multiple anchor templates; ambiguous peaks, insufficient evidence, and out-of-range frames remain unpainted in the resulting point plan. Add anchors after a hidden interval, and put separate camera shots into separate jobs. Set aside independent manual points to assess a candidate. A reliable point only determines **translation**; use an independently verified seam axis/cloth boundary for badge orientation, scale and clearance. This command neither renders a badge nor certifies a production shot.
