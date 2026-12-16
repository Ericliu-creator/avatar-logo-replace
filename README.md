# 数字人服装 Logo 精准替换

Offline tool to replace garbled clothing logos in AI avatar videos with original artwork. **v0.1.0**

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
- 首版不做自动跟踪、非刚性衣褶或手部遮挡。变帧率、HDR、旋转标记不支持。视频会重编码，合成区域外不重绘但不承诺压缩后像素完全相同；支持的原始音轨直接复制并校验。不适用时明确报错。

代码采用 [MIT](LICENSE)。演示来自脚本合成，只用原创虚构品牌和人物。
