# NoneBot 股票热力图定时推送

这个插件会在每个中国股票有效开盘日的北京时间 15:00，调用截图服务截取 `https://map.wenyuanw.me/`，然后把图片主动发送到配置的会话。

它是 [astrbot_plugin_stock_heatmap](../astrbot_plugin_stock_heatmap/) 的 NoneBot2 版本。

## 功能

- 定时任务：默认在有效开盘日 15:00（收盘后）自动推送
- 交易日判断：周末始终休市，法定休市日按 [holiday-cn](https://github.com/NateScarlet/holiday-cn) 判定，取不到数据时安全跳过
- 截图失败重试：默认最多 3 次，间隔 60 秒
- 手动推送：发送【A股热力图】立即截图并发到当前会话，方便验证配置
- 跨平台发送：借助 `nonebot-plugin-send-anything-anywhere` 支持 OneBot v11/v12、QQ 官方、Telegram、飞书、Discord 等适配器

## 安装

项目尚未发布到 PyPI 时，直接把 `nonebot_plugin_stock_heatmap` 目录放进 NoneBot 项目的 `plugins/` 目录，然后安装依赖：

```bash
# 依赖插件
nb plugin install nonebot-plugin-apscheduler nonebot-plugin-localstore nonebot-plugin-send-anything-anywhere

# httpx：NoneBot 本身不自带（只是它的 httpx/all 额外依赖），必须单独装
pip install -r requirements.txt
```

`requirements.txt` 等价于上面两步的合集，也可以直接：

```bash
pip install -r requirements.txt
```

发布到 PyPI 后也可以用：

```bash
nb plugin install nonebot-plugin-stock-heatmap
# 或
pip install nonebot-plugin-stock-heatmap
```

这两种方式会自动带上 `httpx` 与三个依赖插件。

插件会自动 `require` 以下依赖插件：`nonebot-plugin-apscheduler`、`nonebot-plugin-localstore`、`nonebot-plugin-send-anything-anywhere`。

## 配置

| 环境变量 | 说明 | 默认值 |
| --- | --- | --- |
| `STOCK_HEATMAP_TARGETS` | 推送目标列表，JSON 数组，元素为发送目标的 JSON 对象 | `[]` |
| `STOCK_HEATMAP_SCREENSHOT_API_KEY` | 截图服务 API Key，在 screenshots.redbin.cn 控制台创建 | 空 |
| `STOCK_HEATMAP_SCREENSHOT_API_URL` | 截图服务接口地址 | `https://screen.redbin.cn/screenshot` |
| `STOCK_HEATMAP_TARGET_URL` | 待截图网页 | `https://map.wenyuanw.me/` |
| `STOCK_HEATMAP_WIDTH` / `STOCK_HEATMAP_HEIGHT` | 截图视口宽 / 高，范围 1-4096 | `1920` / `1080` |
| `STOCK_HEATMAP_SCALE` | 缩放倍数，范围 1-3，越大越清晰、体积越大 | `1` |
| `STOCK_HEATMAP_DELAY_MS` | 页面加载完成后、截图前再等待的时间，范围 0-60000 | `8000` |
| `STOCK_HEATMAP_TIMEOUT_MS` | 截图服务的页面超时，范围 1000-120000 | `120000` |
| `STOCK_HEATMAP_FULL_PAGE` | 是否截取完整网页，设置 `STOCK_HEATMAP_SELECTOR` 后该项自动失效 | `true` |
| `STOCK_HEATMAP_SELECTOR` | 只截取匹配该 CSS 选择器的元素，留空则整页截图 | 空 |
| `STOCK_HEATMAP_RETRY_COUNT` | 一次任务内最多截图次数，范围 1-10；接口返回 4xx（Key 无效、配额用尽等）时不再重试 | `3` |
| `STOCK_HEATMAP_RETRY_INTERVAL` | 两次截图尝试之间的间隔（秒） | `60` |
| `STOCK_HEATMAP_KEEP_DAYS` | 历史截图保留天数，`0` 表示不清理 | `30` |
| `STOCK_HEATMAP_PUSH_HOUR` / `STOCK_HEATMAP_PUSH_MINUTE` | 定时推送时间 | `15` / `0` |
| `STOCK_HEATMAP_TIMEZONE` | 定时与交易日判断使用的时区 | `Asia/Shanghai` |
| `STOCK_HEATMAP_HOLIDAY_DATA_URL` | 节假日数据地址，必须保留 `{year}` 占位符 | holiday-cn 主库 raw 地址 |
| `STOCK_HEATMAP_ALLOW_MANUAL_COMMAND` | 是否允许用【A股热力图】命令手动推送 | `true` |
| `STOCK_HEATMAP_COMMAND_PRIORITY` | 命令响应器的优先级 | `5` |

### 示例 `.env`

```dotenv
STOCK_HEATMAP_SCREENSHOT_API_KEY=sk_xxxxxxxxxxxx
STOCK_HEATMAP_TARGETS=[{"platform_type": "qq_group", "group_id": 114514}]
```

## 截图范围与等待时间

截图服务支持的参数不止插件默认使用的那几个，其中两个直接影响出图效果：

**`STOCK_HEATMAP_SELECTOR`**（对应接口的 `selector`）只截取页面上匹配该选择器的元素。以 `https://map.wenyuanw.me/` 为例，行情主体是一块 `<canvas>`，页面上的顶栏、侧边栏、图例都在它外面：

```dotenv
STOCK_HEATMAP_SELECTOR=canvas
```

这样出图就是纯热力图本体，和站点自带的「分享」按钮裁出来的范围一致（站点分享图额外用 canvas 画了 logo、网址和时间戳，截图接口没法叠加这些文字，但页面顶栏本身就带标题和周期，需要的话可以不用选择器、整页截图）。选择器写错或页面上没有匹配元素时接口会报错，插件会按 `STOCK_HEATMAP_RETRY_COUNT` 重试，错误信息里有接口原文，便于排查。

**`STOCK_HEATMAP_DELAY_MS`**（对应接口的 `delay`）是页面加载完成后、真正截图前再等的时间。像 A 股热力图这种页面，骨架数据（`/api/heatmap/treemap`）到位后还会通过 SSE 持续推行情快照，canvas 是边收边画的，所以「能打开」不等于「画完了」——默认 8 秒是按这个页面给的，网络慢或者开了 `scale`、设备类型切到 mobile 时可以继续调大（上限 60000）。整页截图时如果画面里有整块空白，基本都是这个值不够。

**`STOCK_HEATMAP_SCALE`**（对应接口的 `scale`）是用更高分辨率渲染页面，不是把出图放大，所以热力图里那些小方块和数字会真的更清楚。代价是体积按倍数平方涨，插件在图片超过 4MB 时会打一条日志提醒——推送走的是 base64，体积还要再乘 4/3，部分 OneBot 实现到那个量级会直接拒收。

接口还有 `quality`（只对 jpeg/webp 生效，插件固定用 png）、`close_popups`、`remove_selectors`、`scroll_delay` / `max_scroll_height`（滚动截图，用于触发懒加载）等参数，当前场景都用不上，有需要可以再加。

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
| `/A股热力图` | `/a-share-heatmap` | 立即截图并发送到当前会话，不受交易日限制，用于验证配置 |

手动推送会消耗截图服务的额度，可以用 `STOCK_HEATMAP_ALLOW_MANUAL_COMMAND=false` 关掉；也可以通过 NoneBot 的权限体系（如 `SUPERUSERS`、自定义 `Permission`）进一步限制。截图期间不会再发送任何文字提示，只有最终成功时的图片或失败时的错误信息。

## 交易日判断

插件使用与参考实现相同格式的 [holiday-cn](https://github.com/NateScarlet/holiday-cn) 年度数据：工作日命中 `isOffDay: true` 时视为休市；周六、周日始终视为股票休市，即使国务院安排了补班也不会发送。节假日数据请求失败时会安全跳过当天，避免误发。

判定使用的“今天”与定时任务一样，都以 `STOCK_HEATMAP_TIMEZONE` 为准（默认北京时间）。在 Windows 上如果缺少 IANA 时区库，插件会退回固定 UTC+8，可通过 `pip install tzdata` 获得完整时区支持。

## 数据目录

截图会按 `stock-heatmap-<日期>.png` 保存在 `nonebot-plugin-localstore` 分配给插件的数据目录中，同一天的截图会覆盖；`STOCK_HEATMAP_KEEP_DAYS` 天以前的截图会在每次推送后自动清理。

localstore 默认使用系统的用户数据目录（Windows 上例如 `%LOCALAPPDATA%\nonebot2\nonebot_plugin_stock_heatmap`），设置 `LOCALSTORE_USE_CWD=true` 后会放到项目目录下的 `data/nonebot_plugin_stock_heatmap/`，也可以用 `LOCALSTORE_DATA_DIR` 指定其他位置。

## 排查

- **报 `ModuleNotFoundError: No module named 'httpx'`**：`httpx` 是插件的直接依赖，但 NoneBot 只在 `httpx` / `all` 额外依赖里才装它，执行 `pip install httpx` 即可（或直接用 `pip install nonebot-plugin-stock-heatmap` 装插件）。
- **定时推送没有发出**：启动日志会提示缺少 `STOCK_HEATMAP_TARGETS` 或 API Key；推送当天是不是交易日、截图是否失败，也会在日志里说明，直接搜插件名即可。
- **命令没反应**：`STOCK_HEATMAP_ALLOW_MANUAL_COMMAND=false` 时手动命令会被拒绝；另外命令需要 NoneBot 的命令前缀（默认 `/`）。截图期间不会发任何提示消息，等待图片即可。
- **截图里内容不全 / 有大片空白**：说明截图时页面还没画完，调大 `STOCK_HEATMAP_DELAY_MS`（见上文「截图范围与等待时间」）。A 股热力图的 canvas 是随行情流式重绘的，等 8-15 秒比较稳。
- **想要站点「分享」按钮那种只截行情主体的效果**：设置 `STOCK_HEATMAP_SELECTOR=canvas`。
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

## 相关文档

- [NoneBot2 插件开发指南](https://nonebot.dev/docs/tutorial/create-plugin)
- [NoneBot2 定时任务](https://nonebot.dev/docs/best-practice/scheduler)
- [NoneBot2 本地存储](https://nonebot.dev/docs/best-practice/data-storing)
- [nonebot-plugin-send-anything-anywhere](https://send-anything-anywhere.felinae98.cn/)
- [截图 API 文档](https://screenshots.redbin.cn/docs)
- [A股热力图](https://map.wenyuanw.me/) / [GitHub](https://github.com/wenyuanw/a-share-heatmap)
