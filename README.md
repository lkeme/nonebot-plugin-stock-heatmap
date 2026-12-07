# NoneBot 股票热力图定时推送

这个插件会在每个中国股票有效开盘日的北京时间 15:00，从 [dapan.app](https://dapan.app/) 拉取 A 股行情数据，在本地绘制成热力图，然后把图片主动发送到配置的会话。

它是 [astrbot_plugin_stock_heatmap](../astrbot_plugin_stock_heatmap/) 的 NoneBot2 版本。

## 功能

- 定时任务：默认在有效开盘日 15:00（收盘后）自动推送
- 交易日判断：周末始终休市，法定休市日按 [holiday-cn](https://github.com/NateScarlet/holiday-cn) 判定，取不到数据时安全跳过
- 本地渲染：直接调用站点的公开行情接口取数，用 Pillow 复刻站点的 Treemap 布局与配色绘制图片，不需要浏览器、不依赖第三方截图服务、不需要 API Key
- 失败重试：默认最多 3 次，间隔 60 秒
- 手动推送：发送【A股热力图】立即生成并发到当前会话，方便验证配置
- 跨平台发送：借助 `nonebot-plugin-send-anything-anywhere` 支持 OneBot v11/v12、QQ 官方、Telegram、飞书、Discord 等适配器

## 安装

> 这个插件不在 PyPI / 插件市场里，`nb plugin install` 只能装依赖插件，装不了它本身。

**第 1 步：把插件目录放进 NoneBot 的 `plugins/`**

`plugins/` 不是 NoneBot 的固定路径，而是你在 `bot.py` 里声明的插件目录。常见配置：

```python
# bot.py
nonebot.load_from_toml("pyproject.toml")   # 读 [tool.nonebot] 的 plugin_dirs
# 或直接
nonebot.load_plugins("src/plugins")        # 目录名可自定义，例如 src/plugins
```

先确认你的 `plugins/` 实际在哪，再把整个 `nonebot_plugin_stock_heatmap/` 文件夹拷进去：

```
<你的 NoneBot 项目>/
└── src/plugins/                 # 你的 plugin_dirs（按实际路径调整）
    └── nonebot_plugin_stock_heatmap/
        ├── __init__.py
        ├── config.py
        ├── holiday.py
        ├── push.py
        └── screenshot.py
```

不要把 `requirements.txt`、`pyproject.toml`、`README.md` 一起拷进 `plugins/`——依赖用下面的命令装，拷进去也不会被读取。

**第 2 步：装依赖（在 NoneBot 项目根目录、用项目自己的解释器执行）**

```bash
# 三个依赖插件走 nb，会自动装到当前环境
nb plugin install nonebot-plugin-apscheduler nonebot-plugin-localstore nonebot-plugin-send-anything-anywhere

# httpx / Pillow 是普通库，nb 装不了，直接用 pip
python -m pip install "httpx>=0.27" "pillow>=10.3"
```

**不需要 `-r requirements.txt`**：那个文件在这个仓库根目录，只在你从仓库源码安装、且当前目录就是仓库根时才有意义。插件运行时只导入库，不读取该文件，所以最稳妥的就是上面直接写包名的命令。

> 如果你确实想让 pip 读这个文件，先把仓库根目录的 `requirements.txt` 下载/上传到服务器上任意目录，然后在该目录执行 `python -m pip install -r requirements.txt`。只拷了插件子目录的话，服务器上并没有这个文件。

**第 3 步：重启 NoneBot**

```bash
nb run        # 或 python bot.py
```

启动日志里出现「股票热力图定时任务已注册」即表示插件加载成功。

### 用哪个 Python / 用哪个 nb

`nb` 和 `python` 必须来自**同一个环境**，否则依赖会装到别处、插件仍然导入失败。服务器上用虚拟环境时请先激活：

```bash
# 假设 venv 在项目下的 .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
which nb                          # 确认 nb 和 python 在同一个 venv
which python
nb plugin install ...
python -m pip install "httpx>=0.27" "pillow>=10.3"
```

如果 `nb` 本身都找不到，可先 `python -m pip install nb-cli`，或直接用 `python -m nonebot run`。

### 现在还需要装 httpx / Pillow 吗？

旧版本截图走第三方 API，只需要 httpx；当前版本改用 Pillow 本地绘制，**Pillow 是必须的**，缺少时插件启动就会直接报错并提示 `pip install pillow`。httpx 仍然用于拉行情数据。可以先执行：

```bash
python -m pip install "httpx>=0.27" "pillow>=10.3"
```

重复安装是安全的，已满足版本要求时 pip 会直接跳过。

### 中文字体

绘制热力图需要中文字体。插件会自动探测 Windows、macOS 和常见 Linux 发行版的字体；如果服务器上没有中文字体（文字会显示成方框），安装系统字体即可，例如：

```bash
# Debian / Ubuntu
apt install fonts-noto-cjk
# CentOS / RHEL
yum install google-noto-sans-cjk-fonts
```

也可以直接通过 `STOCK_HEATMAP_FONT_PATH` 指定任意 `.ttf` / `.ttc` 字体文件。

## 配置

| 环境变量 | 说明 | 默认值 |
| --- | --- | --- |
| `STOCK_HEATMAP_TARGETS` | 推送目标列表，JSON 数组，元素为发送目标的 JSON 对象 | `[]` |
| `STOCK_HEATMAP_TARGET_URL` | 热力图站点地址，插件请求它的 `/api/heatmap/treemap` 接口取数 | `https://dapan.app/` |
| `STOCK_HEATMAP_MARKET` | 市场范围：`all` / `sse` / `szse` / `hs300` / `zza50` / `zza500` / `main` / `cyb` / `kcb` | `all` |
| `STOCK_HEATMAP_PERIOD` | 涨跌周期：`day` / `week` / `month` / `year` | `day` |
| `STOCK_HEATMAP_WIDTH` / `STOCK_HEATMAP_HEIGHT` | 图片宽 / 高，范围 320-8192；字号与间距按宽度等比缩放 | `1920` / `1080` |
| `STOCK_HEATMAP_FONT_PATH` | 绘制中文的字体文件，留空自动探测 | 空 |
| `STOCK_HEATMAP_TIMEOUT_MS` | 请求行情接口的超时，范围 1000-300000 | `60000` |
| `STOCK_HEATMAP_RETRY_COUNT` | 一次任务内最多尝试次数，范围 1-10；参数错误（市场 / 周期非法）不再重试 | `3` |
| `STOCK_HEATMAP_RETRY_INTERVAL` | 两次尝试之间的间隔（秒） | `60` |
| `STOCK_HEATMAP_KEEP_DAYS` | 历史图片保留天数，`0` 表示不清理 | `30` |
| `STOCK_HEATMAP_PUSH_HOUR` / `STOCK_HEATMAP_PUSH_MINUTE` | 定时推送时间 | `15` / `0` |
| `STOCK_HEATMAP_TIMEZONE` | 定时与交易日判断使用的时区 | `Asia/Shanghai` |
| `STOCK_HEATMAP_HOLIDAY_DATA_URL` | 节假日数据地址，必须保留 `{year}` 占位符 | holiday-cn 主库 raw 地址 |
| `STOCK_HEATMAP_ALLOW_MANUAL_COMMAND` | 是否允许用【A股热力图】命令手动推送 | `true` |
| `STOCK_HEATMAP_COMMAND_PRIORITY` | 命令响应器的优先级 | `5` |

### 示例 `.env`

```dotenv
STOCK_HEATMAP_TARGETS=[{"platform_type": "qq_group", "group_id": 114514}]
# 只看沪深 300 的今年以来涨跌
STOCK_HEATMAP_MARKET=hs300
STOCK_HEATMAP_PERIOD=year
```

## 出图说明

热力图按「一级行业板块 → 二级板块 → 个股」三层布局，色块面积按流通市值分配，颜色按涨跌幅着色（红涨绿跌，与站点 classic 主题一致）：

- **板块**：整块图片先按一级行业（电子、银行、食品饮料……）切分，每个板块顶部有一条标题栏，颜色是该板块的加权涨跌幅。
- **二级板块**：板块内部再按二级行业（半导体、消费电子、银行……）分区，个股只在自己的二级板块内排布，避免同行业股票被打散。
- **个股**：面积代表市值权重，颜色代表涨跌幅；格子够大时显示名称和涨跌幅，太小就只保留颜色。

同一份布局和配色来自站点开源的 [a-share-heatmap](https://github.com/wenyuanw/a-share-heatmap)，因此出图效果与站点在线版本基本一致，区别是不再叠加站点顶部工具栏、侧边栏和底部图例。

`STOCK_HEATMAP_WIDTH` / `STOCK_HEATMAP_HEIGHT` 控制图片尺寸，默认 1920×1080（与站点默认视口一致），同屏能看到的股票最多。所有字号、间隙、边框都按宽度相对于 1920 的倍数等比放大，所以提高分辨率不只是拉大图片，文字会同步变清晰——但字号跟着放大后，同屏能看到的股票反而变少：3840×2160 下整图只看得到约「电子」板块的四分之一。实测体积：1920×1080 约 0.35MB、2560×1440 约 0.47MB、3840×2160 约 0.75MB、5760×3240 约 1.15MB（PNG 压缩级别 9）。需要点开原图细看时可以调高，发到群聊里看整体红绿分布则保持 1920 即可；插件在图片超过 4MB 时会打一条日志提醒——推送走的是 base64，体积还要再乘 4/3。

## 获取推送目标

`STOCK_HEATMAP_TARGETS` 需要自己按会话信息写，例如：

```dotenv
STOCK_HEATMAP_TARGETS=[{"platform_type": "qq_group", "group_id": 114514}]
```

多个目标就在数组里追加对象，用英文逗号分隔。

`bot_id` 指定由哪个机器人发送，可写可不写；只有同时连接了多个机器人、且它们都可能发同一个目标时才有必要保留。

`platform_type` 既可以写枚举成员名（如 `qq_group`），也可以写枚举值（如 `QQ Group`）。常见目标类型：

| 目标 | `platform_type` | 必填字段 |
| --- | --- | --- |
| QQ 群 | `qq_group` | `group_id` |
| QQ 私聊 | `qq_private` | `user_id` |
| QQ 频道子频道 | `qq_guild_channel` | `channel_id` |
| QQ 群 / 私聊（OpenID 版） | `qq_group_openid` / `qq_private_openid` | `group_openid` / `user_openid`，另需 `bot_id` |
| Telegram 私聊 / 群聊 | `telegram_common` | `chat_id` |
| Telegram 话题 | `telegram_forum` | `chat_id`、`message_thread_id` |
| 飞书私聊 / 群聊 | `feishu_private` / `feishu_group` | `open_id` / `chat_id` |
| Discord 频道 | `discord_channel` | `channel_id` |
| 开黑啦频道 / 私聊 | `kaiheila_channel` / `kaiheila_private` | `channel_id` / `user_id` |
| OneBot v12 未适配目标 | `unknown_ob12` | `platform`、`detail_type` 等 |
| Satori 未适配目标 | `unknown_satori` | `platform`、`user_id` / `guild_id` / `channel_id` |

完整的发送目标定义见 [SAA 文档](https://send-anything-anywhere.felinae98.cn/)。

## 命令

| 命令 | 别名 | 说明 |
| --- | --- | --- |
| `/A股热力图` | `/a-share-heatmap` | 立即生成并发送到当前会话，不受交易日限制，用于验证配置 |

手动推送会多拉一次行情数据，可以用 `STOCK_HEATMAP_ALLOW_MANUAL_COMMAND=false` 关掉；也可以通过 NoneBot 的权限体系（如 `SUPERUSERS`、自定义 `Permission`）进一步限制。生成期间不会再发送任何文字提示，只有最终成功时的图片或失败时的错误信息。

## 交易日判断

插件使用与参考实现相同格式的 [holiday-cn](https://github.com/NateScarlet/holiday-cn) 年度数据：工作日命中 `isOffDay: true` 时视为休市；周六、周日始终视为股票休市，即使国务院安排了补班也不会发送。节假日数据请求失败时会安全跳过当天，避免误发。

判定使用的“今天”与定时任务一样，都以 `STOCK_HEATMAP_TIMEZONE` 为准（默认北京时间）。在 Windows 上如果缺少 IANA 时区库，插件会退回固定 UTC+8，可通过 `pip install tzdata` 获得完整时区支持。

## 数据目录

图片会按 `stock-heatmap-<日期>.png` 保存在 `nonebot-plugin-localstore` 分配给插件的数据目录中，同一天的图片会覆盖；`STOCK_HEATMAP_KEEP_DAYS` 天以前的图片会在每次推送后自动清理。

localstore 默认使用系统的用户数据目录（Windows 上例如 `%LOCALAPPDATA%\nonebot2\nonebot_plugin_stock_heatmap`），设置 `LOCALSTORE_USE_CWD=true` 后会放到项目目录下的 `data/nonebot_plugin_stock_heatmap/`，也可以用 `LOCALSTORE_DATA_DIR` 指定其他位置。

## 排查

- **报 `ModuleNotFoundError: No module named 'httpx'` / `PIL`**：`httpx` 和 `Pillow` 是插件的直接依赖，但 NoneBot 本身不保证带上。在 NoneBot 项目根目录、用项目自己的解释器执行 `python -m pip install "httpx>=0.27" "pillow>=10.3"`；用虚拟环境时先激活，确保 `python` 和 `nb` 来自同一个环境。
- **图片里的中文显示成方框**：服务器缺少中文字体，安装 `fonts-noto-cjk`（Debian / Ubuntu）或用 `STOCK_HEATMAP_FONT_PATH` 指定字体文件，启动日志里也会有一条警告。
- **报「行情接口返回 HTTP …」**：站点临时不可用或网络问题，5xx / 408 / 429 会自动重试；如果持续失败可以稍后再试，或把 `STOCK_HEATMAP_TARGET_URL` 指向自托管的站点。
- **报「行情接口拒绝了请求参数」**：`STOCK_HEATMAP_MARKET` 或 `STOCK_HEATMAP_PERIOD` 不在允许的取值里，对照上面的配置表修正。
- **定时推送没有发出**：启动日志会提示缺少 `STOCK_HEATMAP_TARGETS`；推送当天是不是交易日、生成是否失败，也会在日志里说明，直接搜插件名即可。
- **命令没反应**：`STOCK_HEATMAP_ALLOW_MANUAL_COMMAND=false` 时手动命令会被拒绝；另外命令需要 NoneBot 的命令前缀（默认 `/`）。生成期间不会发任何提示消息，等待图片即可。
- **想看纯行情、不带板块标题**：目前布局固定带板块标题栏，样式与站点一致；只调整尺寸不会去掉标题。
- **收到的是 `[CQ:image,file=file://...]` 这样的文本而不是图片**：说明 OneBot 实现（go-cqhttp / NapCat / Lagrange）读不到机器人进程里的那个文件路径，常见于两者跑在不同容器或不同用户下。插件现在直接发送图片字节，不再依赖对方读取本地文件；如果仍然出现，请确认适配器版本足够新。
- **时区回退**：日志出现“无法加载时区”说明系统没有 IANA 时区库，此时按固定 UTC+8 计算，可 `pip install tzdata` 解决。
- **发送目标不生效**：日志会说明“没有可以发送到 … 的 Bot”，检查该目标对应的适配器是否已连接；多机器人时给目标加上 `bot_id`。
- **定时任务完全没有触发**：如果设置了 `APSCHEDULER_AUTOSTART=false`，需要自行调用 `scheduler.start()`，否则 `nonebot-plugin-apscheduler` 不会启动调度器。

## 与 AstrBot 版本的对应关系

| AstrBot | NoneBot2 |
| --- | --- |
| WebUI 插件配置 | `.env` 中的 `STOCK_HEATMAP_*` |
| `target_sessions`（UMO 字符串） | `STOCK_HEATMAP_TARGETS`（SAA 发送目标 JSON） |
| `Context.cron_manager` | `nonebot-plugin-apscheduler` |
| `data/plugin_data/<plugin>` | `nonebot-plugin-localstore` 的插件数据目录 |
| `MessageChain().file_image()` | `nonebot-plugin-send-anything-anywhere` 的 `MessageFactory(Image(...))` |
| `aiohttp` | `httpx` |
| 第三方截图 API | 行情接口 + Pillow 本地绘制 |

## 相关文档

- [NoneBot2 插件开发指南](https://nonebot.dev/docs/tutorial/create-plugin)
- [NoneBot2 定时任务](https://nonebot.dev/docs/best-practice/scheduler)
- [NoneBot2 本地存储](https://nonebot.dev/docs/best-practice/data-storing)
- [nonebot-plugin-send-anything-anywhere](https://send-anything-anywhere.felinae98.cn/)
- [Pillow 文档](https://pillow.readthedocs.io/)
- [A股热力图](https://dapan.app/) / [GitHub](https://github.com/wenyuanw/a-share-heatmap)
