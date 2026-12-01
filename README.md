# 遗迹中的信物

纯 Python 的单人冒险。你可以点击网页上的既有行动，也可以让模型理解你用背包工具和场景对象提出的准备方法。规则引擎负责检定、时间、背包和任务状态，SQLite 保存进度。

## 启动

在项目目录使用 Python 3.14 和 PowerShell。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.web:create_app --factory --host 127.0.0.1 --port 8000
```

打开 [本地冒险页面](http://127.0.0.1:8000/)。快捷行动无需密钥，使用自然语言前在启动服务的环境中设置 `LLM_API_KEY` 或 `DEEPSEEK_API_KEY`。也可以通过 `main.py` 启动终端版。

## 第二阶段玩法

- 新开一局，先观察矮墙或挂点，再描述怎么用绳子借力攀爬。攀爬是力量（运动）DC 10，原潜行仍是敏捷（隐匿）DC 12。绳子可以承重，避开守卫是另一回事。
- 在前厅拾取木杆，再描述怎么借石质支点撬动卡门杂物。它辅助原有的运动检定，DC 仍为 10。逐件清理仍是无检定保底。
- 准备只影响当前一次检定，增加 1 分钟。获准后仍需掷骰，优势两骰取高。拒绝、澄清和裁定失败不会占用机会。合法检定一经执行，无论成败，同一交互只能尝试一次。
- 绳子和木杆可重复使用。本阶段省略掉落、磨损及工具留在现场的状态。老存档可续玩，绳子仅加入新局的初始背包。

## 验证

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -v
node --check app/static/app.js
```

模型接口测试使用本地替身，浏览器验收也用固定骰子和替身。真实模型对同义表达、歧义及幻觉声明的理解效果尚未验证。

[第二阶段复刻指南](docs/REBUILD_GUIDE.md)记录数据流、程序与模型的边界，以及如何添加工具。上一阶段见[项目补充说明](SUPPLEMENT.md)。
