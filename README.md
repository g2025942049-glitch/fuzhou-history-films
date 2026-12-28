# 福州历史影像双片

从福州的一间老厝走到塘沽的碱厂，再沿闽江回到十九世纪的马尾。两部纪录短片以地图、照片、档案文字和手绘动画讲述工业、教育与人的选择。

| 影片 | 下载中文字幕配乐版 | 可编辑字幕 | 制作工程 |
|---|---|---|---|
| 碱与脊梁 · 纪念侯德榜 | [MP4 · 09:59.667](https://github.com/g2025942049-glitch/fuzhou-history-films/raw/refs/heads/main/films/hou.mp4) | [hou.srt](subtitles/hou.srt) | [Canvas 场景](hou/scenes.html) · [时间线](hou/timeline.json) |
| 铁与忠魂 · 1884 马江 | [MP4 · 10:06](https://github.com/g2025942049-glitch/fuzhou-history-films/raw/refs/heads/main/films/iron.mp4) | [iron.srt](subtitles/iron.srt) | [Python 合成](iron/render.py) · [时间线](iron/timeline.json) |

**[配乐署名与出处](MUSIC.md)** 逐段列出 Scott Buckley、Kevin MacLeod、Musopen、Kimiko Ishizaka 和 United States Marine Band 等作者及录音来源、时间码与许可。背景音乐已做截取、淡入淡出和响度调整，转载时请一并保留署名。

成片均为 1920 × 1080、24 fps、H.264，配有 48 kHz AAC 立体声背景音乐。字幕已经绘入画面，观看时不用另加字幕轨。SRT 可用于检索、翻译或重新配音。每一部片的时间线同时保存字幕文本和镜内起止秒数。

## 两个故事

**《碱与脊梁》** 从三位与福州有关的人物开篇。侯德榜出海求学，回国参与永利碱厂建设，经历首次试车、费城获奖和战时西迁。最后，一幅流动的制碱工艺图把工厂与土地连在一起。公开剪辑以 12 月 7 日《碱与脊梁——纪念侯德榜_分享版.mp4》为时间基准，沿用开场至致谢的 36 段顺序。原片的花絮字卡和 NG 镜头不收录。1953 年发明证书采用节录排版，老商标与现代包装用纸片动画对照呈现。流程和点位用于示意。

**《铁与忠魂》** 以昭忠祠碑刻开篇，沿船政学堂、战前锚地与战后条约回看马江海战。第 8 至 12 镜在同一张历史战图上逐层标出位置。第 22 镜把航海教材、数学公式、科学图稿和船政铁厂旧影放在一张桌上。片中 796 表示昭忠祠所祀马江殉难者人数，不能据此推算全部伤亡。

两片均为重新编排的公开剪辑。《铁与忠魂》第 22 镜短暂引用一幅宣传画，仓库不提供独立画稿。未收录原始人声、音色模型或表演素材。文案、编程与美术制作使用了 AI 辅助工具。

### 《碱与脊梁》镜头索引

| 时间 | 镜头 | 本版处理 |
|---|---|---|
| 01:10 | 故居厅堂 | 保留无人出镜的移动实拍及厅堂照片 |
| 01:37 | 横渡太平洋 | 恢复《自新大陆》的谱页、手稿与轮船拼贴 |
| 02:13 | 塘沽试车 | 设备图、纸条与试样示意承接原剧本对白 |
| 03:36 | 访谈 | 原剧本的艺术演绎，不能作为历史人物原话引用 |
| 04:03 | 战火 | 以历史地图和当年刊物重编 88.5 秒，未使用转载新闻片 |
| 05:55 | 抉择 | 恢复范旭东语录与原西迁地图的时长 |
| 07:16 | 板书 | 逐步展示食盐用量的计算和两条反应方程式 |
| 09:03 | 碱与肥 | 田垄插画衔接农大与化工的问答 |
| 09:44 | 片尾 | 匿名致谢，省略拍摄花絮 |

片中情景对白和插画用于讲述故事。影片及 SRT 均无原始人声，片中历史图像的年代和出处见[素材表](hou/SOURCES.md)。

## 在本地重建

在仓库根目录运行下列命令。两部片都需要 FFmpeg 和 ffprobe 可在命令行中调用。测试环境为 Windows、Python 3.11+、Node.js 24、Chromium。推荐安装思源宋体或 Noto Serif SC、微软雅黑与楷体。仓库不分发字体。字体和编码器差异会改变字形及输出文件哈希。

### 碱与脊梁

安装 Node.js 20 或更高版本及 Microsoft Edge。默认调用系统 Edge。也可以将环境变量 CHROMIUM_PATH 指向 Chromium 可执行文件。

~~~sh
npm ci --prefix hou
node hou/render.cjs --jobs 2 --out build/hou.mp4
~~~

需要预览时使用下面的命令。每个子镜头输出两张静帧。

~~~sh
node hou/render.cjs --preview build/hou-stills
~~~

每段的 frames 是输出帧数。visuals 中每项依次为场景名、源起点秒数、源终点秒数、时长权重。原动画内部帧率为 30，渲染器按时间重采样到 24 fps。inside、wood、stone、bust 分别是故居的室内空镜、房梁、门前石碑和塑像，HALL 使用厅堂照片。其余场景由 scenes.html 合成。

### 铁与忠魂

~~~sh
python -m pip install -r iron/requirements.txt
python iron/render.py --jobs 2 --out build/iron.mp4
python iron/render.py --preview build/iron-stills
~~~

第 22 镜默认只显示宣传画的图说和出处。若有权使用该图，可在上述命令后添加 --poster "path/to/poster.jpg" 复现带画面的版本。渲染器不会联网获取图片。[画作出处与使用范围](iron/SOURCES.md#第-22-镜的宣传画)。

若字体不在系统默认位置，使用 --font 指定支持中文的字体路径。时间线第一部分为章界，第二部分为 26 个镜头。a 和 b 是片内的起止秒数，cues 里的时间则相对于镜头起点。a0 和 original 用于映射原分镜的动画提示。

两套渲染器都支持 --cache 指定临时目录。若修改素材、镜头或字幕，请使用新的缓存目录。不要在不同工程间复用缓存。

### 合入配乐

以上命令生成无声画面。保持时间线不变时，可以将仓库发行版的配乐直接合入新渲染的视频。下列命令只复制音视频流。

~~~sh
ffmpeg -n -i build/hou.mp4 -i films/hou.mp4 -map 0:v:0 -map 1:a:0 -c copy -movflags +faststart build/hou-scored.mp4
ffmpeg -n -i build/iron.mp4 -i films/iron.mp4 -map 0:v:0 -map 1:a:0 -c copy -movflags +faststart build/iron-scored.mp4
~~~

修改镜头时长后，请按[配乐表](MUSIC.md)重新对齐。只需静音版时，使用上面的无声渲染结果，或执行下面的命令。

~~~sh
ffmpeg -n -i films/hou.mp4 -map 0:v:0 -c:v copy -an hou-silent.mp4
ffmpeg -n -i films/iron.mp4 -map 0:v:0 -c:v copy -an iron-silent.mp4
~~~

### 校验

~~~sh
python verify.py
~~~

校验器检查六个视频文件的流类型、成片帧数、字幕与时间线的一致性，以及发行文件的 SHA-256。两部电影各有一条立体声配乐轨，四段故居素材均无音轨。重新渲染的文件默认放在 build 目录，避免覆盖发行版。

## 许可及署名

- 代码采用 [MIT + No Capture 1.1](LICENSE)，标识为 LicenseRef-MITNC-1.1。这是带使用条件的源码公开许可，详见[上游条款](https://github.com/the-shop/mitnc)。
- 原创图文、解说词、字幕和故居自摄素材按 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) 提供。署名建议为「片名 · g2025942049-glitch · 本仓库链接」，有修改时请标明。
- 第 22 镜引用的张卫齐宣传画**不在 CC 授权范围内**。再次使用该画需另行核实权利。
- 两片含有各自许可的历史图像、馆藏扫描件及第三方照片。请保留[《碱与脊梁》来源表](hou/SOURCES.md)及[《铁与忠魂》来源表](iron/SOURCES.md)。其中署名相同方式共享的图片及其改编部分继续适用 [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)。素材的原有条款优先，不对第三方作品另行授权。
