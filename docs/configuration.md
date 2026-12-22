# 配置与恢复

中文启动器仅适用于另行安装的 Opensky。运行 `manage.py` 时使用 `/usr/bin/python3 -B`。路径支持绝对路径和 `~/`，不会执行命令，也不会展开 shell 变量。

## 按需选择能力

可以从这个例子改起。它使用双模型，把应用别名“算算数”加给 Calculator，续选有效期设为 35 秒，不启用模型联网。

```json
{
  "speech_engine": "dual",
  "speech_idle_seconds": 180,
  "video_followup_seconds": 35,
  "app_aliases": {
    "Calculator": ["算算数"]
  }
}
```

`install` 和 `configure` 都接受 `--config config.local.json`。配置文件采用完整替换语义，未指定的键使用[默认值](../config.example.json)。未知键、重复键、字符串形式的布尔值和相对路径会被拒绝。不要把自己的配置、缓存、应用清单或登录凭据提交到 Git。

| 字段 | 作用 |
| --- | --- |
| `opensky_app` | 原版应用包的位置，默认 `/Applications/Opensky.app`。启动前核对 `app.opensky.desktop` |
| `speech_engine` | `whisper` 使用原版的本机服务程序，`sense` 仅用 SenseVoice，`qwen` 仅用 Qwen，`dual` 先快后慢。中文以外回退到 Whisper |
| `model_directory` | 双模型根目录，下面有 `sense` 和 `qwen` 两个子目录。与 `models.py --directory` 对应 |
| `speech_python` | 非 Whisper 引擎的 Python 可执行文件。默认取 `~/Library/Application Support/OpenskyZhModels/venv/bin/python`，改变模型目录时也要明确配置解释器 |
| `whisper_model` | 留空使用原版附带的 `ggml-base-q5_1.bin`。可指向兼容 whisper.cpp 的本机权重 |
| `whisper_prompt` | 可选识别提示，默认空。不要填入联系人、口令或密码。词表可能让模型补出原句里没有的字 |
| `speech_idle_seconds` | 本机识别服务空闲退出秒数，默认 180，可选 30 到 3600。下次请求会重新加载 |
| `video_followup_seconds` | 搜索后说“第二个就好”的期限，默认 50，可选 5 到 55。桥接服务空闲约 60 秒后退出 |
| `app_aliases` | 已安装应用名或不含 .app 的文件名对应的别名数组。同名冲突会停下 |
| `chrome_pilot_cli` | 默认空。可选已有的 Chrome 随行 CLI 路径，仅供缺少视频客户端时的网页选片使用。没有配置时仍可打开网页搜索 |
| `experimental_messages` | 默认关闭。原型仅做过模拟聊天场景测试。打开后可能搜索联系人、填写内容、在确认后提议发送。请勿用于真实敏感消息 |

### 浏览器口令

“打开浏览器”会查询 macOS 当前用来打开 HTTPS 链接的应用。查询只在本机完成，不访问测试网址，也不更改默认浏览器。若已用 `app_aliases` 给某款应用配置了“浏览器”这个别名，优先使用显式配置。多款应用共用该别名时停止。

“打开 Chrome”“打开谷歌浏览器”指定 Google Chrome。默认浏览器也是 Chrome 时，两类口令都可以直接走 Opensky 的本机快捷操作，悬浮条可能统一显示“打开 Chrome”。明确说“打开 Safari”仍会打开 Safari。

纠错只匹配完整的启动口令。像“流览器”这类近音可以直接修正，“流冷气”需要本机再次识别并确认目标。没有确认就停止。普通听写、搜索内容和否定句不会套用这些替换。浏览器目标不明确或未找到时，不通过 Codex 猜测。

### 可选的 Codex 连接

先检查 `command -v codex` 和 `codex login status`。适配器只接受能识别为 ChatGPT 登录的本机 CLI。查看 [OpenAI 认证说明](https://developers.openai.com/codex/auth/)和[账户用量说明](https://help.openai.com/en/articles/11369540-using-codex-with-your-chatgpt-plan)。需自行确认当前账号有权使用目标模型，CLI 也支持相关参数。

| 字段 | 允许的行为 |
| --- | --- |
| `codex_enabled` | 总开关。单独开启后允许符合规则的纯文字请求，例如“让 Codex 讲个笑话” |
| `codex_cli` | 可执行文件绝对路径，默认 `~/.local/bin/codex`。不在此路径时手动改成实际位置 |
| `codex_screenshots` | 允许符合规则的读屏请求附带整张当前画面。关闭时需要截图的请求会停下 |
| `codex_app_lookup` | 找不到明确应用名时，允许单独提交软件名以查询标准名称。45 秒冷却，同名 10 分钟不再查。只有能在本机索引唯一命中的结果才会打开 |
| `codex_suggest_actions` | 允许模型提出操作，仍交给原版客户端处理。还需启用截图权限。普通任务限一轮，明确的多步任务最多两轮 |

上述四个布尔开关默认均关闭。固定日常口令优先，称呼本身不会触发模型。真要打开 Codex 时，可从仅文字开始。以下示例保留双模型。

```json
{
  "speech_engine": "dual",
  "codex_enabled": true,
  "codex_cli": "~/.local/bin/codex"
}
```

子进程指定 `gpt-6.1-terra`、低推理强度、临时会话和只读沙箱。它不改写全局 Codex 配置。登录类型、参数、模型不兼容时停止，不会自动降级到 API Key 或更换模型。模型名单和计费随账户与时间变化。不要用一条请求的 token 数推算全部订阅时长。

## 登录自启和语音自动连接

默认只安装两个按需启动的本机服务。`manage.py autostart-on` 会额外编译 [OpenskySession](../src/OpenskySession.swift)，向当前用户注册 `~/Library/LaunchAgents/local.opensky.zh.session.plist`。首次启用或登录时，如果 Opensky 没运行，就通过原版的 `--login` 参数在菜单栏启动。选择哪种语音模型仍取决于 `speech_engine`。

辅助程序订阅 macOS 的应用启动通知。只处理配置路径与应用标识均匹配的 Opensky，在内存里核对该进程是否收到了本机语音端口，不保存进程环境。它不修改全局环境、原版安装包或系统权限，不使用麦克风或屏幕。只有在检测到刚启动的原版缺少端口时，才请求正常退出并重开一次。已有其他端口、无法确认连接、原版拒绝退出或当前提供方已改变时，自动修复会停止。原版若改变了对语音端口或启动参数的支持，需要重新核对兼容性。

`manage.py doctor` 的 `attached` 表示进程已接上当前端口，`closed` 表示应用尚未运行，`off` 表示未启用自启，`stopped` 表示登录服务已停止。启用前就已长时间运行的进程不会被自动关闭，必要时从菜单退出再打开一次。`manage.py autostart-off` 和正常卸载都会移除该登录服务。仅退出 Opensky 会让它一直关闭到下次登录或主动打开。

## 文件、权限与数据

- `~/Applications/Opensky 中文启动器.app` 由本机 Swift 编译并临时签名。Swift 启动器完成一次任务便退出。启动器的辅助功能分支限于两个指定应用的搜索、选片与退出抖音播放器。系统授权本身范围更广，源码见 [VideoAccess.swift](../src/VideoAccess.swift)。
- `~/Library/Application Support/OpenskyZh` 存放适配器、索引、路由地址、运行配置及原偏好备份。`usage.jsonl` 记录时间、类别、状态、耗时和收到的 token 统计。输入包含缓存部分。中断的请求可能没有用量回执。该目录含私人信息，请勿公开。
- `~/Library/LaunchAgents/local.opensky.zh.bridge.plist` 和 `local.opensky.zh.speech.plist` 只绑定 IPv4 本机回环地址。控制服务使用随机路径。语音端口遵循上游接口，仅在本机使用，不能将其暴露给局域网。回环地址无法隔离同机的其他进程。
- 客户端可能先向本机服务提交屏幕图片。若开启读屏转发，屏幕上任何可见信息都有可能进入模型输入。敏感词规则不会检查画面里的所有内容。模型推理、打开应用或网站、视频播放使用的网络分别由各自服务提供。
- 原偏好位于 `~/Library/Application Support/Opensky/preferences.json`。安装会修改提供方、地址、自定义模型、中文语音、引导状态及审核设置，采用 `reviewMode=all`，保留其他模型和已有快捷键。原版审核不覆盖启动器直接执行的本地动作。请先在无敏感内容的窗口试用。
- 该安装与其他修改同一份偏好的适配器不能同时控制原版连接。不要在已经配置好的个人版本上直接叠装本项目。

## 恢复和排查

- 不想动现有偏好时，可以先用试装命令。它会在新目录中编译、验证签名并生成本机应用索引，不注册服务。目录包含私人信息。

```sh
/usr/bin/python3 -B manage.py preview --out "$HOME/OpenskyZhPreview"
```

- 文字能用、语音没切换时，先完整退出原版再从中文启动器启动。已运行的进程不会继承后来传入的语音端口。检查 `manage.py doctor` 的结果。
- 客户端存在但不能点选时，先看辅助功能开关、登录状态、遮挡以及应用版本。B 站测试的是 iPad 版哔哩哔哩，抖音测试的是 Mac 客户端。窗口切走、列表变化会让本次选片失效。
- 安装失败时会尝试撤回本次创建的服务和文件。正常卸载用 `manage.py uninstall`。卸载按字段比较原值和当前值，尽量保留后续手动改动。若你已改换自定义连接，卸载不会强行覆盖新连接。备份和停用的启动器移至本机 `OpenskyZh-backup-…` 目录。模型和虚拟环境不会被清理。
- 更换源码版本时先卸载旧版，再安装新版。仅改变本地配置用 `configure`，无须重新签名。系统更新、重编译后可能需要单独核对辅助功能。
