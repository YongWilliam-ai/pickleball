# Archive（兼容与历史）

本目录下的脚本与 prompt **不是日常开发的主线**。当前唯一推荐的解说生成入口是：

**`core_package/run_simple_commentary.py`**

---

## 目录里有什么

| 路径 | 说明 |
|------|------|
| `prompts/pickleball.py` | 旧版「运动级」匹克球解说配置（完整常量）。`core_package/prompts/pickleball.py` 为薄封装，从此处 re-export，供 `sport_loader`、`pipeline/core_generator` 等在**未改 import 路径**时仍能加载。 |
| `scripts/run_pickleball_clips.py` | 旧版多模式入口（clips-only、全场切片、与球追踪/复杂 facts 流程等）。 |

---

## 什么时候需要从 archive 里「拿出来用」

1. **需要旧版 `run_pickleball_clips` 的某一种模式**（例如与旧文档一致的 `--clips-only`、切片、`--reuse-facts` 等），而 `run_simple_commentary` 尚未覆盖。
2. **需要对照或恢复** `archive/prompts/pickleball.py` 里的长 prompt、风格块、示例句（当前简化流程的文案在 `run_simple_commentary.py` 内联）。

---

## 怎么用归档脚本（`run_pickleball_clips.py`）

在 **`core_package` 目录下**执行（保证 `config`、`pipeline` 等包路径正确）：

```bash
cd core_package
source .venv/bin/activate   # Windows: .venv\Scripts\activate

python archive/scripts/run_pickleball_clips.py --help
```

示例（与旧文档类似的 clips-only，路径请按本机调整）：

```bash
python archive/scripts/run_pickleball_clips.py \
  --clips-only \
  --clips-dir ../clips_from_txt_times \
  --job-id my_match \
  --lang zh \
  --no-mux
```

脚本内部已将 `sys.path` 指向 **`core_package` 根目录**，`.env` 仍使用 **`core_package/.env`**，默认 `clips/`、`timeline/` 也相对于 `core_package`。

---

## 怎么用归档里的 prompt 配置

- **运行时加载（sport_loader）**：不要改 import。继续使用 `prompts/pickleball` 模块即可；实现文件在 `archive/prompts/pickleball.py`，由 `prompts/pickleball.py` 转发。
- **直接编辑规则**：改 **`core_package/archive/prompts/pickleball.py`**，保存后无需复制回 `prompts/`（薄封装会读到最新内容）。
- **若希望主线也同步**：简化流程以 `run_simple_commentary.py` 内联 prompt 为准；改 archive 里的 pickleball 文件**不会**自动影响 `run_simple_commentary`，需自行把规则合并进脚本中的 `_PROMPT_*` 等常量。

---

## 与 `run_simple_commentary` 的差异（备忘）

| 项目 | `run_simple_commentary.py`（推荐） | 归档流水线 |
|------|-------------------------------------|------------|
| Prompt | 脚本内联 | `archive/prompts/pickleball.py` + `core_generator` 动态拼装 |
| 入口 | 单一，events JSON + clips 目录 | 多子命令/模式，体量大 |
| 维护 | 当前默认 | 仅兼容旧流程，不保证新功能 |
