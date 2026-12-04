# 白栎礼拜堂知识检索

## 启动与配置

PowerShell 在项目根目录执行：

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m app.knowledge_cli build
.\.venv\Scripts\python.exe -m uvicorn app.web:create_app --factory --host 127.0.0.1 --port 8000
```

WSL 在自己的 Linux 虚拟环境运行：

```bash
python3 -m venv .venv-wsl
. .venv-wsl/bin/activate
pip install -r requirements.txt
python -m app.knowledge_cli build
python -m uvicorn app.web:create_app --factory --host 127.0.0.1 --port 8000
```

自然语言需要已有的聊天模型配置。默认索引文件是 `.knowledge-index.db`，可以用 `CRPG_KNOWLEDGE_INDEX` 改路径。对支持 OpenAI 兼容 embedding 协议的供应商，在服务环境配置 `EMBEDDING_BASE_URL`（接口根路径，不含 `/embeddings`）、`EMBEDDING_MODEL` 和服务要求的 `EMBEDDING_API_KEY`。然后运行 `python -m app.knowledge_cli build --vectors`。服务端设置 `CRPG_KNOWLEDGE_MODE=vector` 或 `hybrid` 并重启。模型或同一模型标识下的维度发生变化时，用 `build --rebuild-vectors`。配置的向量供应商会收到索引正文和查询，语料是开发者维护的虚构背景。

## 来源和权限

知识源在 `app/knowledge/`。文件前 3 行是 `---`、一行 JSON 和 `---`，后面使用 Markdown。参考 `note_read.md` 的受众与发现条件。每份资料只有一套权限，混合可见性的内容应拆成两份。来源由稳定条目 ID、块序号、相对文件、标题路径和真实行号定位。正文按标题和段落切分，过长再分段，单位为 Unicode 字符。默认每块至多 360 字符；每路取 5 个候选，最终证据最多 5 块，每条最多 2 块，标题、归属及正文合计最多 1200 字符。

公共资料显式列出可读主体。对玩家作答还须具备玩家可见许可。马洛的知识边界不会随玩家知道的事情自动扩大。必须同时满足冒险、主体和解锁条件才参与排名。内部资料仅用于本地权限验证，从网页无法选择该主体。冒险里已向玩家展示并保存在纪事中的引用会随原回复恢复，源失效只阻止新问答继续使用旧索引。

## 检索与诊断

关键词采用 NFKC、领域别名、多字中文双字组和 BM25。标题权重加倍，地点和人物只提供轻微排序加权。向量归一化后精确计算余弦，混合按 RRF 排名，默认每路 5 个、常数 60，同分按块 ID。候选不足时关键词不会补随机结果。向量近邻只是候选，分数不当作回答置信度。

```powershell
.\.venv\Scripts\python.exe -m app.knowledge_cli query "马洛为何保护遗迹" --subject entrance_guard
.\.venv\Scripts\python.exe -m app.knowledge_cli evaluate --split holdout --mode all
.\.venv\Scripts\python.exe -m app.knowledge_cli trace adventrue.db 游戏ID 请求ID
```

本地 trace 读取同一请求保存的合法候选、排名、引用、耗时和实际可得用量。网页只收到通过核验的引用。编辑、删除或撤销权限后重新运行 `build`，更新在单次 SQLite 事务生效。不变文本复用向量缓存；检索前会核对源文件指纹，不自动重建。

## 第四阶段初版验证结果

以下是 `0fcc684` 初版的旧语料结果。多块证据优化使用扩大后的语料和块级标注，见[测试与量化记录](VERIFICATION_METRICS.md)。

基线 `849921a` 的 18 项测试通过。第四阶段通过 23 项 unittest 和 JavaScript 语法检查。固定向量测试验证权限、融合、缓存、维度、超时和重建协议，只验证确定性行为。

[评估集](../evaluation/knowledge_questions.json) 有 16 道开发题和 10 道保留题。离线评估用标注路由，未评估聊天模型分类。索引快照版本为 `2a7c46031187005e`，语料 20 块。默认 k=5，索引于评估前刚构建，无查询缓存。

| 模式 | 实际运行 | Recall@5 / Hit@5 / MRR@5 | 无答案题有候选 | 越权候选／证据 |
| --- | --- | --- | --- | --- |
| 关键词 | 22 道进入检索，16 道计入召回 | 1.00 / 1.00 / 1.00 | 4 / 6 | 0 / 0 |
| 向量 | 未配置真实 embedding | — | — | — |
| 混合 | 未配置真实 embedding | — | — | — |

多证据题按命中的标注条目占比计算 Recall，再做宏平均；Hit 只要求命中一个。无答案题和不走检索的题不参与召回分母。同一道无答案题返回相关候选不等于生成了错误答案。实际失败例子包括告示牌未解锁时检索仍命中其他公开背景，以及询问马洛是否目击信物被取走时检索出信物来历。主持人必须区分相关性与证据支持；空引用会使用不知道的程序回应。结果含实际耗时和上下文长度，详见 [结果文件](../evaluation/results.json)。

尚无聊天模型或真实 embedding 凭据。真实质量验收抽查保留集里的歧义追问、未解锁告示牌、NPC 未目击、传闻归属和提示注入，记录回复是否被引用支持。固定替身不能证明这一点。关键词模式每个普通背景问题最多调用一次解释、一次回应；向量或混合另有一次查询 embedding。格式修复有界，索引构建额外消耗批量 embedding。
