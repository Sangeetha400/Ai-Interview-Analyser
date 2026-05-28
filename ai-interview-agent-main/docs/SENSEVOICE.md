# SenseVoice 与本仓库的关系

本目录下的 [`SenseVoice/`](../SenseVoice/) 基于 [FunAudioLLM/SenseVoice](https://github.com/FunAudioLLM/SenseVoice)，为跑通 **HTTP 转写服务**（`api.py`）做了裁剪与本地改动。

## 运行 `api.py` 仍需要的文件

- `api.py`、`model.py`、`requirements.txt`
- `utils/`（`model.py` 依赖）
- `LICENSE`、README（版权声明与上游说明）

已删除：官方 demo、WebUI、导出脚本、Docker、DeepSpeed 配置、微调示例数据、GitHub Issue 模板等（与当前「独立 ASR 服务」无关）。

## 把 SenseVoice 纳入你的 Git 仓库

当前若用 `git clone` 拉在 `SenseVoice/` 下，**里面会自带一个嵌套的 `.git`**。主仓库有两种常见做法，二选一。

### 做法 A：作为普通目录提交（推荐：你已改过 `api.py`）

1. **备份** `SenseVoice/api.py` 等到别处（可选）。
2. 若 `SenseVoice` 仍是 `git clone` 出来的，会带有嵌套目录 **`SenseVoice\.git`**，需要先删掉，主仓库才能跟踪里面的文件：

   ```powershell
   Remove-Item -Recurse -Force .\SenseVoice\.git
   ```

   若 PowerShell 提示 **找不到路径 `.git`**，说明嵌套仓库已删除或本就不是 clone（例如复制来的目录），**跳过此步即可**。

3. 在主仓库根目录：

   ```powershell
   git add SenseVoice
   git commit -m "Add trimmed SenseVoice service (api + local patches)"
   ```

之后上游更新需手动对比 [官方仓库](https://github.com/FunAudioLLM/SenseVoice) 再合并，注意保留你对 `api.py` 的修改。

### 做法 B：Git 子模块（便于同步上游，本地改动要另想办法）

```powershell
git submodule add https://github.com/FunAudioLLM/SenseVoice.git SenseVoice
git submodule update --init --recursive
```

子模块跟踪的是**官方提交**，你对 `api.py` 的修改会被 `git submodule update` 覆盖，除非：

- 维护自己的 **Fork** 并把子模块指到 Fork；或  
- 用 **subtree** / **补丁文件** 管理差异。

若你更在意「少维护、能 `git pull` 上游」，用子模块 + Fork；若更在意「一份仓库自包含、改动能直接 commit」，用 **做法 A**。

## 与主应用（Agent）对接

主项目 **默认** `STT_BACKEND=sensevoice_http`，将录音 **原样 POST** 到 SenseVoice 的 `POST /api/v1/asr`（需在 `.env` 配置 `SENSEVOICE_BASE_URL`）。语种由前端当前界面语言（`zh`/`en`）随每次转写请求传入，**不再**使用 `SENSEVOICE_LANG` 环境变量。详见根目录 `README.md` 与 `.env.example`。

## 模型与缓存

模型由 ModelScope 下载；可通过环境变量将缓存放到非 C 盘（见 `SenseVoice/api.py` 顶部注释与 `MODELSCOPE_CACHE`）。

## 本地试音文件

请勿把个人录音提交进仓库。`SenseVoice/.gitignore` 已忽略常见试音扩展名；若有其它命名，可自行补充规则。
