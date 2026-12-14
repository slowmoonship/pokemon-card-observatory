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
