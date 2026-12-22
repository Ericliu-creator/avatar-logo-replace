# AI 视频 Logo 修复｜Logo Replacement for AI Avatar Videos

把 AI 数字人视频里画错的服装 Logo 换成标准透明 PNG。不重绘人物，保留受支持的原始音轨，全程本地处理。

Replace garbled logos on clothing in AI avatar videos with original PNG artwork. This offline Python/FFmpeg tool uses manually marked four-corner keyframes and optional OpenCV motion tracking for perspective-aware placement.

[![左：AI 生成的乱码徽章；右：换回标准 Logo。点击播放 2.5 秒对比。](demo/yunmeng-before-after.jpg)](demo/yunmeng-before-after.mp4)

左：原视频的乱码徽章。右：标准 Logo 替换。 [播放 2.5 秒无声对比 / Watch the 2.5-second comparison](demo/yunmeng-before-after.mp4)

[快速试跑](#试跑) · [下载最新版 / Latest release](https://github.com/Ericliu-creator/avatar-logo-replace/releases/latest) · [版本路线](ROADMAP.md) · [如何贡献](CONTRIBUTING.md)

## 试跑

需要 Python 3.10+、FFmpeg/ffprobe（包含 libx264）。下方命令生成并处理一段虚构品牌样片，无需上传素材。也可以先看 [6 秒合成样片对比](demo/preview/before-after.mp4)。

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

## v0.2.3：已有硬徽章的动态替换 / Guided rigid-badge replacement

**已有且颜色可分的硬徽章**可用新模式：在几个参考帧上圈住徽章附近的小范围，指定原徽章底色及「正面／侧边／不可见」。程序每帧在对应区域找真实可见轮廓，正面按透视替换，侧边只换底色，不画字；背面、超出锚帧范围、检测歧义或超出锚点距离时原样保留。原片的模糊伪标可能因此重新可见，先审片再使用。**没有原徽章的衣料**仍用原四角或衣料跟踪模式。

1. 用 `python avatar_logo.py frame input.mp4 0 ref-0.png` 导出参考帧，再导出角度、光线或可见状态改变的帧。
2. 在浏览器本地打开 [标徽章区域.html](标徽章区域.html)。在每张原尺寸截图上框住徽章附近小范围，避开其他同色物；从原牌平坦有色处取色，不取字或高光。翻面前后和整段首尾都标。工具不会往网页上传图片。
3. 导出 `badge-track.json` 后运行：

```sh
python avatar_logo.py render input.mp4 official-logo.png badge-track.json output.mp4 --report badge-report.json
```

示例引导文件（坐标和帧号用自己的）：

```json
{
  "width": 1280,
  "height": 720,
  "rigid_badge": {
    "source_color": "#603744",
    "edge_color": "#9A1317",
    "max_anchor_gap": 24,
    "failure": "hide",
    "anchors": [
      {"frame": 0, "state": "front", "roi": [590, 355, 110, 55]},
      {"frame": 22, "state": "front", "roi": [660, 362, 95, 50]},
      {"frame": 23, "state": "edge", "roi": [718, 362, 32, 48]},
      {"frame": 28, "state": "hidden"},
      {"frame": 41, "state": "front", "roi": [510, 352, 90, 55]},
      {"frame": 62, "state": "front", "roi": [572, 350, 115, 60]}
    ]
  }
}
```

- 搜索框 `[x,y,width,height]` 用原尺寸像素。连续同状态锚帧之间只插值搜索框（以及可选取色），不是插值徽章。不同状态之间保持上一个状态，直到新的锚帧。单个可疑区域无覆盖；有多个相似候选时不选其一。可用 `failure: "error"` 遇到不可靠的可见帧即停，不写结果。
- 可为单个锚点加 `source_color` 适应灯光变化，或设置全段 `edge_source_color`。可酌情调 `color_tolerance`（默认 26；过宽可能接近背景）。透明字形图稿用 `face_color` 指定新底色；有完整有色底的 RGBA 图稿可以省略。默认边缘继承新底色，也可显式设置 `edge_color`。极细、颜色无法分辨、被挡或过曝时可能跳过。前景手工遮挡仍可用，但不能用本模式自动抠手或补画被挡面；复杂遮挡优先标不可见。
- 使用 Pillow、NumPy 和带 `setts` 的 FFmpeg（建议 5.1 或更新），此模式不要求 OpenCV。接受兼容的 MP4/MOV（有明确时长、视频起始 PTS 为 0 的 SDR 素材），支持原始 CFR/VFR 视频时间戳和兼容原声音轨；导出后核对每帧时间戳及每个音频包的内容和时间。不符合限制的文件会报错；很长或异常密集的 VFR 镜头应先按镜头拆开。视频重新编码，不承诺合成区域外的压缩像素逐位相同。旧模式仍按原规则用 CFR。

Use **guided rigid-badge mode** only when an existing, color-distinct badge is visible. Mark small search windows and explicitly label front, edge, and hidden spans. The original contour drives the front replacement; a visible narrow edge receives color only, never letters. Uncertain or hidden frames are left alone, which may leave the old mark visible. This is not automatic cloth tracking, 3D pose recovery, or occlusion detection. In compatible MP4/MOV files, video timestamps and copied audio packets are verified against the source.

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

代码采用 [MIT](LICENSE)。试跑样片由脚本合成，使用虚构品牌和人物。


## 云梦实拍式数字人对比 / Yunmeng avatar comparison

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
