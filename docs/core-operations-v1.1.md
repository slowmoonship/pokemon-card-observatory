# V1.1.0 RELEASE-READY 运维与发布手册（五卡包）

状态：V1.1.0 RELEASE-FINAL 上线修正完成，待执行正式 core-state 发布、PR #9 合并与 Pages 部署（本轮执行记录随后更新）。上线修正前正式站为 V1.0.1（`main f6aaebc` / `binance-state 9239ec4`）。

## 1. 旧版自动更新链路核对（2026-12-16 实际检查）

核对对象：`scripts/bw_operate.sh`、`scripts/bw_operate.py`、`scripts/bw_daily.py`、`scripts/bw_public.py`、`scripts/bw_rollforward.py`、`.github/workflows/pages.yml`、`.github/workflows/review.yml`、`binance-state`、`obs-state`、Paseo 实际插件数据与任务状态。

```mermaid
flowchart TD
    U["Ubuntu 本地<br/>ops-release 固定目录"] --> P["Paseo Automations Script 模式<br/>job_305faef56cfaed96 · 每 10 分钟 Asia/Shanghai"]
    P -->|启用时| B["bw_operate.sh check<br/>按 boot ID 去重 · 最多 3 次 · 退避 600/3600s"]
    P -->|当前 enabled=false 已暂停| X["不采集 · 最后手动运行 2026-12-15"]
    B --> D["bw_run.sh daily-update<br/>SQD / BSC RPC 增量采集完整 UTC 日"]
    D --> S["私有证据根 binance-v1-evidence/round5<br/>支付 / NFT 供应 / 资产检查点"]
    S --> C["release-candidate / audit<br/>离线重放、投影与独立审计"]
    C --> G["bw_public.py 校验并推送<br/>binance-state 三文件"]
    G --> W["GitHub Actions pages.yml<br/>每日 02:00 UTC 或手动 main"]
    O["obs-state<br/>Collector Crypt 检查点"] --> W
    W --> C2["ledger 复核 + prepare 构建站点"]
    C2 -->|校验通过| H["GitHub Pages"]
    C2 -->|校验通过| O
```

核对要点：

- **触发方式**：Paseo 插件 `paseo-automations` 以 Script 模式运行 `scripts/bw_operate.sh check`，crontab `*/10 * * * *`、时区 `Asia/Shanghai`、工作目录 `/home/alex/slowmoonship/TCGCard/ops-release`、超时 1860 秒，退出码 20 视为跳过；`exposeToAgents=false`。Paseo 原生 schedules 目录为空。实际 `jobs.json` 中该任务 `enabled=false`，`status-summary.json` 列为 `pausedJobs`；最后运行是 2026-12-15 手动触发的 4 次（一次 SQD HTTP 529 失败、一次同 boot 退出 20、两次 `publish-data` 成功）。
- **实际执行时间**：不是旧文档所称的无人值守每日运行；当前采集暂停，`binance-v1-evidence/ops/state.json` 的最后 `uploadedThrough=2026-12-13`、`remote=9239ec4`。GitHub Actions `pages.yml` 计划为 UTC 02:00（北京时间 10:00），实际开始受队列影响；`review.yml` 在 PR 到 `main` 时构建只读候选。
- **采集位置**：本地私有证据根 `/home/alex/slowmoonship/TCGCard/binance-v1-evidence/round5`（`complete.json`、日文件、快照、日志）；公开投影只写 `binance-statistics.json`、`player.json`、`manifest.json` 到 `binance-state`（当前 3 文件，commit `9239ec4`）。Collector Crypt 独立检查点写 `obs-state` 的 `state.json`。
- **私有/公开边界**：`bw_public.py` 白名单校验两份公开 JSON，内容版本由文件 SHA-256 计算；`prepare.py` 校验公开摘要、版面与无本地路径。私有库、原始回执、钱包地址不进入 `binance-state`/`obs-state`。
- **分支与 Pages 关系**：`pages.yml` 固定读取 `binance-state` 的 SHA 与 `obs-state` 的 `state.json`，构建后仅在 Actions 内写 `obs-state`（`state.json` 单文件提交），由 `deploy-pages` 部署；`binance-state` 由 Ubuntu 侧审计后普通推送。失败时 `pending.json` 保留待上传，Actions 构建失败不会部署。
- **失败保留与恢复**：本地 `ops/state.json` 记录 boot/attempts/retry/pending；失败保留已有检查点，普通失败退避 10 分钟、HTTP 429/529 至少 1 小时；`publish-data` 可恢复待上传队列，远端冲突要求人工核对 manifest，禁止 force push。真实增量采集依赖 Ubuntu 在线，因此关机期间会延后，下次合法运行补齐遗漏完整 UTC 日。

## 2. 日常更新入口（V1.1.0 五卡包）

确定性入口（不调用 AI，不新增常驻服务/定时器）：

```bash
cd /home/alex/slowmoonship/TCGCard/multi-pack-repo
scripts/update_core.sh run --state-branch core-state-candidate
```

- 只从已验证检查点增量续跑：Fair 仅刷新头部列表并下载缺失的已完成 Set；BSC 仅扫描 `covered_to+1..head-64`；SQLite 仅追加新 Set/新 CheckoutSuccess 行并更新受影响分区；不会重扫历史区块或重下全部历史数据。
- 每步有独立超时、请求预算、重试/退避、本地锁；运行日志与指标保存在 `multi-pack-evidence/release-ready/runs/<run_id>/`，异常追加到 `release-ready/anomalies.jsonl`，最近成功状态在 `release-ready/last-update.json`。
- Ubuntu 关机期间允许暂停；下次运行从检查点自动补齐遗漏区间。若没有数据变化（同检查点重复运行），返回幂等 no-op，不重复追加记录、不产生新状态提交。
- 日常无人值守时可复用现有 Paseo Script 机制（不新增 Docker/常驻服务/第二套定时器）：在正式切换获批后，把旧任务命令改为固定目录下的 `scripts/update_core.sh run --state-branch core-state --allow-production-switch`（cwd 为审核后的固定 detached 目录；超时 3600 秒；退出码 3=锁冲突、4=图片/产品构建失败、5=候选状态校验或发布失败，均保留上一有效版本并写异常日志）。**本轮未修改 Paseo 任务，也未启用新命令**。AI 仅用于异常分析：数据源接口变化、卡牌身份无法匹配、官方回购规则变化、连续更新失败。

## 3. 数据状态保护与公开候选

- 三份核心文件 `core-packs.json`、`core-species.json`、`core-global.json` 由同一次构建生成，共享同一 `data_version`；构建先写入隔离 staging，全部统计与图片校验通过后才原子替换仓库文件。
- 日期严格区分并写入数据：链上事件覆盖区块/日期、已完成 Set 归档时间/最新抽取日、Fair 快照采集日、官方配置观测时间、聚合生成时间；`site_published_at` 仅在真实部署元数据中写入，历史卡牌估值时间保持 `unknown`。
- `core_state.py` 构建自包含候选状态树：三份核心 JSON、`image-index.json`、`manifest.json`、`assets/cards/*`、`assets/packs/*`。校验器逐字段拒绝私有键（钱包/付款/tx 哈希等）、Ubuntu 本地绝对路径、RPC/API 凭据、多余研究缓存、哈希/大小不符以及版本/日期不一致；完整状态通过校验后一次性单提交推送，不出现三份 JSON 版本不一致。
- 图片规则：已有且哈希正确的缓存不重复下载；仅排行榜新目标、缺失/损坏缓存或确需恢复时下载；新图片校验来源域名、卡牌身份与评级字段并记录 SHA-256。下载失败时中止构建、保留上一完整有效版本并记录异常，不替换错误卡面、不删除真实排名条目。
- 官方配置刷新检测回购规则（90/3600s、85/86400s、50/259200s）：若公开配置变化，停止发布受影响的回购模型结果并记录异常，等待规则重新核验。

## 4. 运行失败与恢复

```mermaid
flowchart TD
    F["任一步失败或异常"] --> A["写入 anomalies.jsonl 与本次 run-report"]
    A --> K{"失败阶段"}
    K -->|Fair / RPC / 官方快照网络| C["保留已验证检查点与上一有效数据；有限重试/退避；下次从检查点续跑"]
    K -->|中断/进程退出| L["锁释放；SQLite 幂等 INSERT OR IGNORE；从 covered_to 与缺失 raw 继续"]
    K -->|回购规则变化| R["停止发布受影响模型；人工复核规则后再运行"]
    K -->|图片失败或候选损坏| P["staging 丢弃；仓库文件与 core-state-candidate 不变；记录异常"]
    C --> V["再次运行 update_core.sh run"]
    L --> V
    R --> V
    P --> V
    V --> O["校验通过后恢复发布候选状态"]
```

- 锁：`release-ready/update.lock` 防止并发运行。
- 中断恢复：链上块在 SQLite 提交后才推进 `covered_to`；Fair 详情文件原子写入，缺失只补缺；观测站增量按 `(pack_id,set_id)` 跳过已入库 Set；重复执行不产生重复行。
- 过期数据防护：失败或重复 no-op 不会推进日期或推送新状态；构建只从固定 SHA 的已验证状态取数，并要求页面 `data_version`、`data_observed_on` 与 manifest 一致。
- 回滚上一候选/正式状态：选择已验证的历史 `core-state*` commit 或状态目录，用 `core_state.py verify` 核验后以普通 revert/回退提交恢复（禁止 force push），再触发 Pages/候选构建；网站代码回滚使用 `git revert`，不使用 reset/强推。修改前数据/快照保存在 `multi-pack-evidence/release-ready/pre-snapshot/`（仓库 bundle、DB 备份、原报告与核心 JSON/SHA-256），恢复演练在隔离目录验证。

## 5. 正式切换及回滚步骤（本轮未执行）

1. 用户明确授权后合并 PR #9；确认候选 CI 与 `review.yml` 均通过。
2. 将已验证状态发布为正式 `core-state`（当前脚本默认只允许候选分支，正式分支需要显式 `--allow-production-switch` 授权参数；本轮未调用），确认远端 `core-state` 可独立校验。
3. 合并后的 `main` 运行 `pages.yml`：读取固定 SHA 的 `core-state`、`binance-state` 与 `obs-state`；`core-state` 缺失/损坏/版本不一致时 prepare 失败且不部署。
4. 手动触发一次 Pages 发布并核对 HTTP、页面数据版本、截止日期与资源哈希；保留 `core-state` 与新页面的回滚点。
5. 另行获批后更新 Paseo Script 任务为确定性 `update_core.sh` 命令并启用；本轮保留旧任务原样（当前暂停）。
6. 回滚：把 `core-state` 普通回退到上一已校验提交（新提交，不强推），或回退 PR/发布提交；重新触发 Pages；如需恢复采集数据库，在隔离副本中按 `pre-snapshot` 清单恢复后重新审计。

## 6. 已知数据限制

- Lucky 抽中后逐卡 BBBV 提升规则未公开，正式回购概率/金额保持 `unknown`；仅展示历史参考卡值口径，不自动推断。
- 公开 `pull-history` 无 `checkoutId`/Set ID，BBBV 匹配仍是“同一 NFT 在任一已完成历史 Set 等值”的字段关系支持，不是逐笔精确关联。
- 实际回购闭环到账样本仍为 0；首小时/1–24 小时/24–72 小时回购是当前规则对历史全渠道卡池的模型情景，不是实际到账，也不是币安渠道独立模型。
- Fair `valueInUsd` 无逐卡估值时间，估值日期保持 `unknown`；Set 形成时间不是估值时间。
- 卡牌版别：命中既有目录的版别严格保留；其余为标题解析临时版别，不宣称全部官方目录版别已独立确认。
- 全局 CheckoutSuccess 金额是事件记录金额，未逐笔与 USDT Transfer 对账，不等同于已核验实际付款到账。
- 在售/未完成 Set 不进入历史统计；仅保存其公开 Set 元数据；新完成 Set 在下次增量更新后并入。

## 7. 本轮发布前演练记录（2026-12-16）

| 演练 | 结果 | 证据 |
|---|---|---|
| 1 真实历史检查点增量更新 | PASS | 从 3,716 Set / 889,881 卡位 / 950,998 CheckoutSuccess 事件继续至 3,734 Set / 895,998 卡位 / 956,867 事件；确定性入口 run-3 耗时 319.2s、网络请求 24 次、证据数据增长 24,640B（不含快照与运行日志）、CPU user 214.0s / sys 93.2s、峰值 RSS 1.24GB |
| 2 相同检查点重复执行 | PASS | `unchanged=true`，DB 行数、三份核心 JSON 哈希、`last-update.json` 与候选状态 SHA 均不变（11.5s） |
| 3 Fair API / RPC 请求失败 | PASS | 注入本地失败端点：退出非零、写异常日志，DB 检查点/核心文件/候选 SHA 均未变 |
| 4 候选数据文件损坏 | PASS | 篡改/追加字节后 `core_state.py verify` 与 `prepare.py` 均拒绝，旧候选 SHA 未变 |
| 5 新排行榜卡面下载失败 | PASS | 隔离测试断言失败时清单/排行/旧资产不变，成功后才写入并校验哈希与身份 |
| 6 进程中途退出恢复 | PASS | 隔离模拟 SIGKILL 释放锁；复用已落盘 raw chunk、SQLite 幂等重放；同检查点重复与状态回退重放均无重复行 |
| 7 过期数据伪装最新 | PASS | 修改页面日期但 manifest 未同步时校验收敛失败；失败演练未推进任何发布时间/截止日期 |
| 8 候选公开状态 Actions 独立构建 | PASS | `core-state-candidate` 固定 SHA + `core-candidate.yml` 离线校验/构建（不调用私有库、AI、实时图片下载，不部署） |
| 9 恢复修改前数据与网站版本 | PASS | `pre-snapshot/` 的 7ab9e61 bundle、DB 快照、核心 JSON 与报告；隔离重建旧站核心 JSON 哈希逐字节一致，恢复 DB 为 3,716 Set / 889,881 卡位 / 950,998 事件 |

RELEASE-FINAL 上线修正后候选状态分支：`core-state-candidate`，commit `c216b04ad7ec83750daea2f4733e789733ac4562`，`data_version=v1.1.0-8d024fe52ddc1fec`（正式 core-state 与 merge/部署结果见最终报告）。修正前候选快照保留在 `multi-pack-evidence/release-final/pre-snapshot/`。


## 8. RELEASE-FINAL 上线修正与正式运行约定（2026-12-16）

仅处理三项上线修正，未增加页面功能或重建视觉体系：

- **不完整 UTC 当日标注**：`build_product_data.py` 为 `core-global.json` 每个每日行写入 `complete` / `incomplete`。最新已扫描区块所在 UTC 日期 `chain_event_covered_through_day` 尚未结束，标记 `incomplete=true`、`complete=false`；历史日期为完整日。页面每日趋势柱、悬浮提示、明细表与口径说明均显示“不完整当日（UTC 尚未结束）/ Incomplete UTC day (not ended)”，明确不视为完整日数据。`core_state.py verify` 强制校验该标记与日期一致。
- **远端状态独立校验**：`core_state.py` 推送后与幂等跳过时均通过全新临时 Git 仓库重新读取远端分支 SHA、fetch 远端树、校验 manifest、逐文件哈希/大小、资源引用、版本与日期；不再只读本地对象。新增 `core_state.py verify-remote`，`update_core.py` 幂等跳过同样调用远端独立校验。
- **旧统计口径修正**：全局统计统一使用事件级 `checkout_raw` 口径；当前五包 Binance Wallet 渠道为 **306,670 抽、241,300 CheckoutSuccess 事件、22,095,572 USDT 事件记录金额**（非逐笔 USDT Transfer 对账）。此前按抽展开 `checkout` 表重复计权产生的旧抽取数量、金额与事件计数不再使用；PR #9 描述与本运维文档已同步修正。
- **每日更新与补跑**：Paseo Automations Script 任务（非 AI Agent）按 Asia/Shanghai 每天 09:00 执行稳定生产目录中的 `scripts/update_core.sh run --state-branch core-state --allow-production-switch` 入口；插件原生 catch-up 窗口用于开机立即补跑错过的运行，脚本外层负责同日成功去重、失败有限重试、并发锁与异常日志；无数据变化 no-op 计为当日完成。旧 `job_305faef56cfaed96` 暂停配置保留为回滚证据，确认新机制正常后不再启用。
- **网站发布联动**：数据更新成功后若当日既有 Pages 构建已完成且线上仍是旧数据版本，按版本去重触发一次必要 Pages 构建；Pages 部署端按 `data_version` 跳过同版本重复部署。网站继续独立运行，不依赖 Ubuntu 在线。
