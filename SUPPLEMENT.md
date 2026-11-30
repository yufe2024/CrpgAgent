# 遗迹中的信物 Python 版补充说明

当前版可以通过终端新建冒险、用编号行动、保存进度并续玩。配置模型密钥后也可以用自然语言行动。行动由现有 Python 规则引擎结算，模型负责解析意图和补充氛围描写。

## 启动与续玩

在项目根目录使用 Python 3.14。以下命令适用于 PowerShell，已有 `.venv` 时可跳过第一行。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

终端会显示存档 ID 和当前场景的行动。输入编号执行，输入 `q` 退出。默认存到当前目录的 `adventrue.db`。自定义路径可用 `--db`，续玩时使用同一个数据库文件和对应 ID。

```powershell
.\.venv\Scripts\python.exe main.py --resume <存档ID>
```

在启动程序的终端设置 `LLM_API_KEY` 或 `DEEPSEEK_API_KEY` 即可使用自然语言。模型地址、名称、超时和思考模式由 `app/config.py` 读取。对话上下文保留本次运行最近六条消息，续档恢复角色、位置、线索和回合进度。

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
- 当前 SQLite 行动缓存保存状态和结算，重放返回当轮快照。参考版还有聊天记录和完整响应缓存。当前入口是终端，桌面参考版还提供网页和 HTTP 接口。

## 验证与回溯

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -B try_adventure.py
```

本机运行通过 6 项测试。规则演示以 8 回合、17 分钟完成。终端入口也通过了无密钥提示、第一回合退出、续档通关和重新打开已完成存档的验证，结果同为 8 回合、17 分钟。模型测试使用本地 HTTP 替身。

- `1e2bee8` 修复 SQLite 存档和行动重放。
- `bdf4619` 补充终端入口、依赖、模型异常处理与回归测试。
