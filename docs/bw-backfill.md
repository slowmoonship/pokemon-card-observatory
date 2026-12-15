# BW 手动更新与发布候选

从实施工作树 pr7 执行。需要 Python 3.11+、requests、第三轮只读档案、目录库和已恢复的私有工作目录。首次迁移保留第四轮原件，将历史 gz、anchors.json、coverage.json、flow 复制至私有目录。后续只复用该目录。

```sh
E=../binance-v1-evidence
R="$E/round5"
DB=../../pokemon-card-observatory/data/processed/renaiss-r3/catalogue.sqlite
python3 scripts/bw_update.py "$E/round3" "$R" "$DB" --mode daily-refresh --budget 160
python3 scripts/bw_update.py "$E/round3" "$R" "$DB" --mode historical-backfill --logs 10 --repair 10 --receipts 400 --budget 430
python3 scripts/bw_update.py "$E/round3" "$R" "$DB" --mode stage
```

两条任务独立运行。每日任务锁在 daily/update.lock，历史重放和投影锁在 update.lock。预算按 RPC 子调用计，流式请求每次计一。失败时命令非零退出并在 stderr 输出 ALERT。requests.jsonl 按来源记录尝试、字节、状态、空数组、缺块、异常及耗时。遇到 429 或 529 等待 Retry-After 并停止本轮。不通过换账号、代理或并发重试恢复。只在服务恢复后手动续跑。

## 历史线

11 月 24 日公告前 5 笔单列。11 月 25 日至 12 月 2 日优先高密度日期，每五次主查询为其他日期保留一次。联网前核对九个日界哈希及链头。Pocket 按合约、CheckoutSuccess、pack 过滤，每组最多五个 500 块查询，组间至少六秒。官方 BSC 回执每组最多 50 笔，组间至少两秒。上次传输失败的批次缩小重试。短缺口按 125 块复核。coverage.json 的 gaps 是未对账编号闭区间，unqueried 是未查询主分片，repairQueue 是可复核子分片。falseEmpty 仅计已由子查询找回日志的空主分片。仍有缺号就保留缺口，不推断退款、失败、取消或收入。

省略所有联网参数可离线重放。检查 error-*.json 的时间及队列，已成功补齐的文件可保留原错误记录。历史回执、日志、付款人及扣款金额交叉校验，Gas 按交易去重。snapshots/current.json 指向内容寻址的本地研究快照。失败时保留旧指针。回滚时按 previous 找回旧文件，核对 SHA256 与文件名，复制为独立目录的 binance-research.json，使用 preview_binance.py 在新目录复核，再切换受管预览。

## 最新日期线

从第三轮完整窗口或 daily/complete.json 后一日开始。日界前后区块、64 确认、区块哈希、机器计数器、付款、批量、Gas、首尾及最大批量回执和供应净变动全部核对后才推进日期。流页按范围和末块哈希缓存。缺块或重组时隔离受影响目录，复核之前的锚点并从最后可信日恢复。空日必须有计数器和供应量证据。失败日期不发布零。

新日共用既有 NFT 枚举，在 daily 下增量重放转移，核对库存 getter、余额和供应，按订单与 Token ID 复核兑换。资产更新失败不撤销已验证付款日。下次重试补齐 rollforward.json。库存比例使用样本独立 NFT 作分母，已验证回流比例使用观察到离库的样本作分母。两者均不证明现金回购。历史物种研究仍按原快照标明日期。

## 公开审核

stage 仅生成私有目录下的 candidate.json。人工检查与 web/binance-statistics.json 的字段差异、日界、覆盖和生命周期计数后再更新审核摘要。不得上传缓存、持有人、原始订单、卡图、私有估值或授权草稿。未归属的共享代理出款不进入 BW 现金回报。千抽仍需兼容的连续历史输入、跨池规则及当时报价。

GitHub Actions 的 review.yml 只在 PR 复算公开种子、执行测试、验证摘要与构建指定目录。公共 RPC 可以核验近期块头与少量回执。归档可用性、配额及私有快照依赖使完整长期回填不适合当前临时 runner。生产调度、部署及外部告警渠道均未启用。回滚公开候选时使用已核验的上一版 Actions 产物。

## 第八轮增补

三个自动化入口统一为 `scripts/bw_run.sh <daily-update|history-repair|release-candidate>`，`--help` 给出用法；退出码 0 成功、1 管线失败、2 用法错误、3 锁冲突（bw_update.py 对 BlockingIOError 显式退出 3）。各入口日志写入 `round5/automation-<entry>.log`，失败在 stderr 输出 ALERT。RPC 节奏、Retry-After 与错误队列仍由管线自带机制处理，入口不需要逐项人工判断。

浏览器回归入口为 `tests/browser.sh <public|local> <port> [faces-dir]`：套件内部所有操作有界（img.decode 对每图竞速计时、页面默认超时、组合与总看门狗），外层 `setsid` + `timeout --signal=KILL` 兜底，失败清理只杀本套件进程组。故障注入仅限本地模式且只拦截 assets.tcgdex.net：`FAULT_INJECT=stall|slow|abort-all|abort-half`。外部图床降级时，卡图套件可用预取字节确定性复核：`round8/faces_prefetch.py` 低并发抓取并记录每字节来源 URL、状态与 SHA256，`FACES_IMAGE_CACHE=round8/faces-cache node tests/browser_bw_faces.cjs` 按缓存兑现路由；实时路径仍是默认。

独立审计与缺口修复证据在 round8：`audit_independent.py`（第二路径，不引用管线代码，15 项检查）、`rpc_sample.py`（只读公共 RPC 有界抽样）、`gap1126_probe.py` 与 `gap_wide_probe.py`（宽缺口窗口按 125 块有界复查，走管线 batches() 计量）。修复顺序：先离线计算宽窗口，再探查，再 `history-repair` 重建并核对 coverage.json。

## 第九轮操作手册

在仓库根目录运行。需要 Bash、Linux flock、Python 3.11+、requests 和上文所述私有归档。可设置 EVIDENCE_ROOT 指向含 round3 和 round5 的私有父目录，CATALOGUE_DB 指向目录库。勿放入仓库。

```bash
scripts/bw_run.sh status
scripts/bw_run.sh daily-update --budget 250
scripts/bw_run.sh history-repair --logs 10 --repair 10 --receipts 180 --budget 250
scripts/bw_run.sh release-candidate
scripts/bw_run.sh audit
scripts/bw_run.sh preview-public
scripts/bw_run.sh preview-local
```

日更独立执行。历史补档按需运行，重复批次的总预算和停滞上限见 `python3 scripts/batch_backfill.py --help`。两条线均可单独接离线 release-candidate。该入口关闭网络预算，重放、生成私有 candidate.json、进行机械对账并独立解码付款。仅当各阶段退出 0 后才可审核。它不会改动公开种子、预览目录或发布站点。更新期间保留历史分片和日界检查点，关机后重跑原命令。锁冲突退出 3，其他异常查看 automation-*.log 和错误队列。日更付款已完成但资产未完成时先恢复 daily-update，历史快照拒绝使用过时资产。

审计默认只读指定快照清单中的证据。首次生成清单冻结已核编号、历史及日更边界、每个证据文件路径与 SHA256。整笔回执与区块内交易字段分开计数。缺乏可重放证据时停止审核。缓存增长由 pending 单独列出候选编号、缺失回执、重复及冲突，结果保存在私有 pending-audit.json。复查旧版时保留原始文件和清单，执行以下命令。

```bash
R="${EVIDENCE_ROOT:-../binance-v1-evidence}/round5"
N=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["name"])' "$R/snapshots/current.json")
python3 scripts/bw_audit.py replay "$R" "$R/snapshots/$N" "$R/snapshots/$N.manifest.gz"
python3 scripts/bw_audit.py pending "$R" "$R/snapshots/$N" "$R/snapshots/$N.manifest.gz"
```

公开投影仍需人工审核。逐字段核验后更新公开 JSON 和 prepare.py 摘要，使用全新私有构建目录。预览入口已有服务时查询受管 PID，否则前台启动，需分别在两个终端运行。回滚时选择 previous 对应的研究快照和同版本已审核公开构建，保留原目录，校验摘要后恢复配对构建。禁止用私有构建作为公开根目录。

```bash
T=$(mktemp -d)
cp "$R/snapshots/$N" "$T/binance-research.json"
python3 scripts/prepare.py --out "$T/public"
python3 scripts/preview_binance.py "$T/binance-research.json" "$T/local"
python3 -B -m unittest discover -s tests
tests/browser.sh public 8792
FACES_IMAGE_CACHE="$R/../round8/faces-cache" tests/browser.sh local 8793 "$T/local"
```

浏览器测试依赖 Playwright 及 Chromium，可用 PLAYWRIGHT_MODULE 和 CHROMIUM 覆盖路径。主流程指向已启动的端口，卡图专项第三个参数指向独立构建。卡面仅限本地研究，缓存必须提供每个完整 URL 的文件名及 SHA256。抓取脚本属于私有证据，不随仓库发布。

### Manual gate recovery

From the checkout, after boot, use the same private EVIDENCE_ROOT and CATALOGUE_DB as the previous run. Run in the foreground.

```bash
scripts/bw_run.sh status
BW_TIMEOUT_SECONDS=3600 scripts/bw_run.sh daily-update --budget 250
scripts/bw_run.sh release-candidate
scripts/bw_run.sh audit
```

Check each exit before continuing. A daily checkpoint is separate from the reconciled snapshot. For a partial run (4), check daily/complete.json against the height and supply in daily/rollforward.json and retry daily-update. A lock conflict (3) means wait for the other run. Inspect automation-*.log and requests.jsonl before retrying failure (1), timeout (124), interrupt (130), termination (143), or unknown status. External timeout can send TERM and itself return 124. Use the built-in deadline to distinguish expiry. A killed run leaves a .running marker. Check for an active worker before retrying the same entry. Never clear a lock to force progress. A retained snapshot alone does not establish success.

Offline repair uses `scripts/bw_run.sh history-repair --logs 0 --repair 0 --receipts 0 --budget 0`. Keep the old reviewed projection until manual approval. Verify the paired directories before starting preview-public and preview-local. No scheduler is installed.
