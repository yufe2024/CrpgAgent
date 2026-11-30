# 遗迹中的信物 Python 版补充说明

当前版提供网页和终端两个入口，共用 Python 规则引擎与 SQLite 存档。配置模型密钥后可以用自然语言行动，模型负责解析意图和补充氛围描写。

## 启动与续玩

在项目根目录使用 Python 3.14。以下命令适用于 PowerShell，已有 `.venv` 时可跳过第一行。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.web:create_app --factory --host 127.0.0.1 --port 8000
```

浏览器打开 [本地冒险页面](http://127.0.0.1:8000/)。可以点击快捷行动或地图上的可达地点，刷新时会恢复当前浏览器的存档和最近 20 轮记录。网页默认使用当前目录的 `adventrue.db`，可通过 `ADVENTURE_DB` 指定其他文件。

终端入口会显示存档 ID。输入编号行动，输入 `q` 退出。终端用 `--db` 指定数据库，用 `--resume` 加载该数据库中的存档 ID。

```powershell
.\.venv\Scripts\python.exe main.py
.\.venv\Scripts\python.exe main.py --resume <存档ID>
```

在启动程序的终端设置 `LLM_API_KEY` 或 `DEEPSEEK_API_KEY` 即可使用自然语言。模型地址、名称、超时和思考模式由 `app/config.py` 读取。网页从存档读取最近六条消息作为模型上下文，终端使用本次会话的最近六条消息。

## 修复的明显错误

| 原问题 | 处理 |
| --- | --- |
| 新数据库只建行动表，创建或读取游戏时缺少 `games` 表 | 初始化时创建两张表，已有表继续使用 |
| 两条写入 SQL 多了一个双引号，提交基线调用保存行动时也缺少参数 | 修复 SQL 定界符，纳入工作区原有的传参修正 |
| 行动读取与写入之间可能有其他请求更新同一存档 | 同一事务内检查请求 ID 和存档版本，旧版本提交会被拒绝，避免覆盖新进度 |
| 模型 HTTP 响应不是 JSON 对象时可能抛出未处理的异常 | 转为业务层可处理的 `ModelError` |
| `main.py` 为空，仓库缺少安装依赖的清单 | 补上终端入口和经过本机验证的依赖版本 |

## 与桌面参考版的逻辑差异

- 当前版用内容文件中的 `flags`、出口条件和效果描述驱动路线与场景。桌面 `crpg` 的 Go 引擎用 `EntrancePermission`、`DoorOpen` 等字段与引擎分支表示这些状态。
- Go 版在入口放行或前厅门打开后拒绝该场景的再次交互。当前版主要限制同一个已尝试的检定，部分无骰交互或其他尚未尝试的检定仍可能执行并消耗回合。是否统一这个行为取决于想要的玩法。
- 当前网页复用桌面版 HTML、CSS、JavaScript 和 SVG。Python 适配层生成页面所需的角色、地图、线索和行动列表。当前网页重试已结算的请求时返回最新存档和纪事，参考版缓存当轮完整响应。新增行动记录随存档保存，已有存档可继续读取，早于这次更新的行动缺少可显示的输入记录。

## 验证与回溯

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -B try_adventure.py
```

本机运行通过 7 项测试。规则演示、终端续档和网页接口均以 8 回合、17 分钟完成。网页测试还验证了服务重启后恢复已完成的游戏和行动纪事，以及重复请求不推进回合。在实际浏览器中观察告示牌、出示留言，再刷新，线索、行动记录和已解锁的地图入口均保留。模型测试使用本地 HTTP 替身。

- `1e2bee8` 修复 SQLite 存档和行动重放。
- `bdf4619` 补充终端入口、依赖、模型异常处理与回归测试。
- `c65d77c` 复用旧版网页并接入 Python API 与行动纪事。
