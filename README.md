# Opensky 中文启动器

在 Apple Silicon Mac 上用普通话控制 [Opensky](https://github.com/saadkamal/opensky)。先说“在 B 站搜西湖日出的视频”，看完结果，再说“第二个就好”。
> 第一次用？[打开《Opensky 中文启动器 · 保姆级安装与上手完整笔记》](docs/Opensky中文启动器-保姆级安装教程笔记.pdf)（PDF，5 页）

这是独立维护的社区适配器。**中文识别和日常口令在本机处理，默认关闭 Codex**。不用改原版应用包，也不用提供 API Key。搜索和播放仍要访问视频平台。使用 Codex 需要另行配置。

| 试着说 | 会发生什么 |
| --- | --- |
| “打开计算器”“把飞书打开” | 查本机应用索引。别名有冲突就停下 |
| “打开浏览器”“打开 Chrome” | 前者跟随 Mac 默认浏览器，后者指定 Google Chrome。也可以说“打开谷歌浏览器” |
| “向下滚动”“往上翻两页” | 通过 Page Down 或 Page Up 翻页，焦点需要在正文里 |
| “这页标题是什么” | 用本机 Apple Vision 识别画面上方的标题，读不清就说明 |
| “贾维斯，在抖音搜索熊猫的视频” | 优先用桌面客户端搜索并切到视频分类 |
| “第二个就好” | 默认在 50 秒内核对原窗口、搜索词和排名，点一次 |
| “打开 B 站并找猫咪的视频播放” | 搜索并点开第一个可识别的普通视频 |

“贾维斯”是开始听写后可选的句首称呼。它不能从关闭状态唤醒麦克风。软件只在明确的平台位置把误听的“地上”当作 B 站，例如“打开地上”。“在抖音搜地上的猫”会保留原词。

## 安装前

- 已测试 macOS 27.2.1、Apple M4、16 GB、[Opensky 0.9.7](https://github.com/saadkamal/opensky/releases/tag/v0.9.7)。仅面向 arm64 macOS，其他版本的控件及本地接口可能不同。
- 先安装原版应用到 `/Applications/Opensky.app`。需要 Apple Command Line Tools 提供的 Swift 编译器和 `/usr/bin/python3`。如果 `xcode-select -p` 找不到工具，运行 `xcode-select --install`。
- 安装时先从菜单退出 Opensky。无需退出日常 Codex。下面的命令使用普通用户执行。
- 安装会在当前用户下建立两个由 launchd 按需唤起的本地服务，备份原偏好，并把 Opensky 当前连接改为本机自定义服务。**原版和启动器共用一份 Opensky 偏好**。已有自定义提供方的用户请先读[变更和恢复说明](docs/configuration.md)。

```sh
git clone https://github.com/Undefeated-man/opensky-zh.git
cd opensky-zh
/usr/bin/python3 -B manage.py check
```

## 选一种安装方式

### A · 中文日常使用，推荐双模型

额外需要原生 arm64 Python 3.13 和约 952 MB 的模型文件，另有 Python 依赖。以下命令在单独的虚拟环境中安装依赖。先确认 `python3.13 --version` 可用。

```sh
models="$HOME/Library/Application Support/OpenskyZhModels"
python3.13 -m venv "$models/venv"
"$models/venv/bin/python" -m pip install --only-binary=:all: -r requirements-dual.txt
/usr/bin/python3 -B models.py dual --download
/usr/bin/python3 -B manage.py install --config config.dual.json
```

模型来自 Hugging Face 的 [SenseVoice Small INT8](https://huggingface.co/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17) 和 [Qwen3-ASR 0.6B 4-bit](https://huggingface.co/mlx-community/Qwen3-ASR-0.6B-4bit)。下载脚本固定仓库版本并校验大小与 SHA-256。推理时使用本地目录。先让 SenseVoice 处理明确短口令，需要复听才加载 Qwen。

### B · 快速试用，使用原版自带 Whisper

```sh
/usr/bin/python3 -B manage.py install
```

无需额外下载模型。建议先试“现在几点了”“向下滚动”。在本机一组 14 条合成视频口令中，内置 Whisper 命中预期动作和参数 3 条，双模型命中 14 条。这组样本很小，包含调试时用过的说法。[查看实测方法和限制](docs/testing.md)

已经安装 B 版，想换双模型时，先执行 A 中安装依赖和下载权重的命令，再用 `/usr/bin/python3 -B manage.py configure --config config.dual.json` 替代再次安装。

## 开始使用

```sh
/usr/bin/python3 -B manage.py doctor
open "$HOME/Applications/Opensky 中文启动器.app"
```

1. 默认从中文启动器打开。它把本机语音端口传给新启动的 Opensky 后退出。如果原版已在运行，请先从菜单退出再启动。也可以启用下方的登录自启。若升级后识别突然变差，在 Opensky 运行时再执行 `/usr/bin/python3 -B manage.py doctor`。
2. 按原版设置里的快捷键呼出悬浮条。新装默认 `⌥⇧Z`，已有快捷键会保留。确认正在聆听再说口令。新装不会自动开启聆听。
3. 按实际需要给原版应用麦克风、屏幕录制和辅助功能权限。要做 B 站或抖音的桌面选片，还需单独给「Opensky 中文启动器」辅助功能权限。只试普通话、翻页和应用启动时，可以不给启动器这项权限。

可选的系统权限提示可用以下命令唤起，是否授权由你在系统设置中决定。

```sh
open -gn -a "$HOME/Applications/Opensky 中文启动器.app" --args --video-access
```

桌面操作限定在代码支持的哔哩哔哩和抖音客户端，macOS 授予的辅助功能权限本身范围更广。客户端存在但没权限、要验证或无法核对搜索结果时会停止。找不到客户端才打开网页。默认网页只搜索，自动选片需要单独配置兼容的 Chrome 随行 CLI。

### 可选的登录自启和语音自动连接

希望每次登录后自动接上已配置的本地语音模型，可以在安装完成后执行一次以下命令。

```sh
/usr/bin/python3 -B manage.py autostart-on
```

Opensky 会在菜单栏待命。直接打开原版或更新后重启时，如果新进程没有收到语音端口，辅助程序会请求它正常退出，再带上端口打开一次。手动退出 Opensky 后保持关闭。无须同时开启原版的登录启动选项。

此功能默认关闭。开启后会常驻一个轻量进程 `OpenskySession`。用 `/usr/bin/python3 -B manage.py autostart-off` 关闭并移除它，不影响正在运行的 Opensky。详见[工作方式与检查方法](docs/configuration.md#登录自启和语音自动连接)。

## 配置、检查和卸载

复制 `config.example.json` 为 `config.local.json` 后编辑。建议从已有配置出发，未写入的选项回到默认值。`configure` 更新服务和索引，保留启动器签名。

```sh
cp config.example.json config.local.json
# 编辑并保存 config.local.json，双模型用户把 speech_engine 设为 dual
/usr/bin/python3 -B manage.py configure --config config.local.json
/usr/bin/python3 -B manage.py usage
```

应用别名、模型位置、复听引擎、内存释放时间、选片期限、Codex 文字与截图权限均有[配置说明](docs/configuration.md)。默认不调用 Codex，也不启用实验性消息功能。启动器只对本适配器的路由负责，请留意 Opensky 当前选择的服务。

卸载前退出 Opensky，运行 `/usr/bin/python3 -B manage.py uninstall`。卸载会停用这两个服务、移出启动器、恢复仍由本项目管理的偏好，并保留本机备份与模型。系统辅助功能授权可在系统设置里单独撤销。

## 源码与验证

- [Swift 启动入口](src/VoiceLauncher.swift) · [视频控件访问范围](src/VideoAccess.swift)
- [语音双模型](src/recognizer.py) · [中文口令](src/daily.py) · [本地分流与用量](src/bridge.py)
- [桌面选片](src/desktop_video.py) · [Codex 子进程](src/model.py) · [复现测试](docs/testing.md)

```sh
/usr/bin/python3 -B -m unittest discover -s tests
```

本仓库自写代码按 [MIT](LICENSE) 发布。Opensky 由 Saad Kamal 与上游贡献者维护，适用[上游许可](https://github.com/saadkamal/opensky/blob/v0.9.7/LICENSE)。仓库不分发原版应用、第三方模型、外部 CLI、个人日志或账号凭据。各项依赖与服务遵循各自许可和条款。
