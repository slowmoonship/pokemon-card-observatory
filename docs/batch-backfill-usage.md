# 批次回填执行程序

`scripts/batch_backfill.py` 在 `bw_update.py` 单次历史回填之外提供多批次循环、失败分类、停滞停止和检查点日志。它不绕过 `bw-backfill.md` 中的任何限流、预算或锁规则：每个批次仍是一次完整的 `resume.sh historical-backfill` 调用，由 `bw_meter` 强制执行子调用预算，由 `update.lock` 排斥并发。

## 基本用法

```sh
python3 scripts/batch_backfill.py \
  --max-batches 20 \
  --logs 80 --repair 50 --receipts 400 --budget 550 \
  --max-total-budget 11000 \
  --integrate-after-error
```

主要参数：

- `--max-batches`：批次上限。
- `--logs / --repair / --receipts / --budget`：每批次的子预算，语义同 `bw_update.py`。
- `--max-total-budget`：全部批次累计计划子调用上限，防止预算在循环中失控。
- `--max-minutes`：整轮墙钟上限。
- `--min-progress` 与 `--max-consecutive-no-progress`：连续 N 批新增核验数低于阈值即停止。
- `--max-errors`：连续失败批次上限，触发后以退出码 2 结束。
- `--integrate-after-error`：见下文安全条件。
- `--resume`、`--private-root`、`--log-file`：覆盖默认的 resume.sh、私有研究目录和日志路径。

## 进度度量

进度只读私有检查点 `coverage.json` 的 `paid`（已核验抽取数）与 `missingShards`，从不解析子进程 stdout。每个批次前后各读一次，差值即本批新增；日志 `batch_backfill.jsonl` 追加记录批次号、退出码、新增、快照名与剩余缺口，重复执行时批次号从既有日志续排，同一批缓存重跑不产生重复计数。

## 失败分类与 `--integrate-after-error`

失败类别先取私有目录中最新的 `error-*.json`（`quota`/`overload`/`access`/`transport`/`history`/`span`/`rpc`），其次 stderr 特征（锁竞争、`header not found`、预算耗尽）。

整合批次（`--logs 0 --repair 0`，仅处理已缓存分片）只在失败类别允许时执行。**以下类别绝不整合，直接按失败计数**：

- `quota`、`overload`：数据源要求停止本轮，遵守 Retry-After 与停轮规则；
- `access`：凭证问题；
- `transport`：网络故障，重试无意义；
- `locked`：另一实例持有锁；
- `budget`：预算耗尽。

`history`（归档节点缺块）等类别下，已落盘缓存仍可安全整合。整合失败立即以退出码 2 停止，绝不在子进程失败后继续产出"成功"状态。

## 退出码

- `0`：至少一个批次成功，且因批次用尽、停滞、预算或墙钟正常停止。
- `1`：参数或路径错误。
- `2`：连续失败达到上限、整合失败、或全部批次失败。
- `130`：Ctrl-C 中断。中断信号转发给子进程，等待其退出后才结束；已写入的检查点与缓存保持原子完整。

## 模拟故障测试

`tests/test_batch_backfill.py` 使用伪造的 resume 脚本覆盖：检查点进度度量、安全/危险类别的整合闸门、整合失败退出码、全失败退出码、累计预算上限、批次号续排、锁竞争抑制整合、Ctrl-C 检查点保留。运行：

```sh
python3 -B -m unittest tests.test_batch_backfill
```
