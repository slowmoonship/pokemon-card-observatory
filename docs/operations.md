# Pokémon Card Observatory 运维手册

本手册适用于 PR #7 的发布候选。合并之前，生产站继续执行 main 上的旧工作流。合并意味着允许下一次定时发布。请在审批前保持 PR 开放。开机采集与 Pages 发布分别控制。

## 运营架构

```mermaid
flowchart TD
 U[Ubuntu 开机] --> P[现有 Paseo daemon]
 P --> S[Automations 脚本 每十分钟检查]
 S --> B{boot ID 与重试状态}
 B -->|已完成或退避| X[本地退出 20]
 B -->|可执行| D[增量采集完整 UTC 日]
 D --> F[私有支付和 NFT 检查点]
 F --> A[离线快照与独立重放]
 A --> C[公开字段投影与对账]
 C --> G[GitHub binance-state]
 G --> W[Actions 每日全站构建]
 W -->|校验通过且已批准上线| H[GitHub Pages]
```

[原生 Schedules 和 Heartbeats](https://paseo.sh/docs/schedules) 使用 Agent。这里使用 [Automations](https://paseo.sh/zh-CN/plugins/versun/automations) 的 Script 模式。插件以主机用户权限运行，继承其环境。仅信任审核过的版本，不提供额外 API 凭据。保留原生调度模块，关闭插件向交互 Agent 提供工具的选项。插件数据位于 `$PASEO_HOME/plugin-data/paseo-automations/`，包括 jobs.json、settings.json、runs 和 logs。默认每项保存 200 条历史，频繁跳过也会占用历史。插件启动时可在 720 分钟窗口内补最近时隙。

## 开机判断

```mermaid
flowchart TD
 T[十分钟时隙或立即运行] --> L[获取独占锁并读取 Linux boot ID]
 L --> Q{已完成、退避中或次数耗尽？}
 Q -->|是| X[不联网退出]
 Q -->|否| R{待上传文件存在？}
 R -->|是| Y[核对摘要和父提交并续传]
 R -->|否| C{检查点落后或资产未完成？}
 Y --> C
 C -->|否| N[记录无需更新]
 C -->|是| D[按日补齐至昨天 UTC]
 D --> A[资产续算、离线重建、独立审计]
 A --> V[生成公开版本并验证上传]
 N --> F[记录本次开机完成]
 V --> F
```

持久状态在私有证据根的 `ops/state.json`。checked、success、retry 为 Unix 秒。through 是审计日期，uploadedThrough 是远端核实日期，checkpoint 可能因资产仍在核验而更靠前。重启 daemon 沿用同一 boot ID。主机连续开机跨日后，已完成的周期不会再请求新日，需手动 run 或下次开机。每个自动周期最多三次尝试，每次跨日共用 250 次调用及 900 秒采集上限，完整命令 1800 秒，插件 1860 秒。一般失败退避十分钟，429 或 529 至少一小时，同时遵守服务端更长等待。预算耗尽和校验冲突需检查后手动恢复。

## 日常操作

1. 在 Paseo 侧栏打开 **自动化任务 → 全部 → Pokémon Card Observatory · 数据更新**。首次打开时核对插件来源。详情可查看频率、目录、最近运行和日志。启用或暂停只操作该项。暂停后确认已有进程是否结束。
2. **立即运行** 执行 check，遵守本次开机记录。强制重新检查请在固定运营目录的终端执行下列 run，仍须遵守服务端限流。无需打开 Agent 聊天。
3. 日志在私有证据根的 `round5/automation-*.log` 和 `round5/daily/requests.jsonl`。返回 0 表示成功，no-new-days 表示没有新增完整日。20 为跳过，2 为参数错误，3 为锁冲突。底层退出 4 表示付款已有检查点、资产仍不完整，外层会报告失败。检查磁盘占用，保留审计清单引用的证据。
4. 只在生产批准后，通过 [Pages 工作流](https://github.com/slowmoonship/pokemon-card-observatory/actions/workflows/pages.yml) 的 Run workflow 选择 main 手动发布。每日计划为 UTC 02:00，北京时间 10:00，实际开始时间取决于队列。PR 检查与每周历史签名复核各自独立。

```bash
cd ~/slowmoonship/TCGCard/ops-release
scripts/bw_operate.sh status
scripts/bw_operate.sh dry-run
scripts/bw_operate.sh audit
# 需要主动更新或恢复时按需选择一条
scripts/bw_operate.sh run
scripts/bw_operate.sh publish-data
```

status 和 dry-run 只查看本地状态及目标。audit 离线重放并重新计算投影。publish-data 优先恢复待上传版本，未排队时审计当前候选，不发起链上采集。保留相邻的 binance-v1-evidence 和原项目只读 catalogue.sqlite。固定运营目录是独立的 detached HEAD 克隆，脱离 [Paseo 工作树生命周期](https://paseo.sh/docs/worktrees)。升级时先暂停，确认目录干净，手动获取审核通过的 SHA，核对完整哈希后执行 `git switch --detach <SHA>`，运行回归、dry-run 和 audit，复验后再启用。禁止定时 pull 或执行远端脚本。

## GitHub 数据流

```mermaid
flowchart TD
 R[维护者审核 PR] --> M[main 网站代码、公式、素材和测试]
 L[Ubuntu 审计通过的公开投影] --> B[binance-state 两份 JSON 与摘要清单]
 M --> A[每日或手动 Actions]
 B --> A
 O[obs-state Collector Crypt 独立检查点] --> A
 A --> C[核验 Collector Crypt 并构建完整站点]
 C -->|仅 Actions 写入| O
 C -->|产物白名单通过| P[Pages]
```

只上传 binance-statistics.json、player.json、manifest.json。内容版本由两份公开文件的 SHA-256 决定，生成时间不参与去重。公开样本、图片来源、旧日历史与统计定义固定。新增日期核验区块和供给连续性、批次、付款、兑换和物种持仓。未知不补零。当前公开契约不能表达的日期（包括无付款且不能满足现有付款投影的日期）停止发布，改规则需重新审核。清单校验用于发现损坏，分支写权限仍是信任边界。

| 研究项 | 运营范围 |
|---|---|
| 支付、Gas、NFT 供应、流转与兑换 | 增量脚本已有，依赖 SQD 与 RPC；付款检查点和资产检查点分开核验 |
| 已归档 Set 的付款、NFT、版别、物种和参考价值 | 离线重算已有三个 Set，保留原始 reference_at 和 observed_at 的研究边界；新样本入库需人工核验 |
| 新售罄 Set、新付款到具体 NFT 及版别、新价值与采集时间 | 缺少可靠开放的增量来源，未实现无人值守闭环，不轮询受限卡池 |
| 汇率、外部成交、图像来源 | 保留已核验窗口，更新和扩展需单独审查 |

## 故障与恢复

```mermaid
flowchart TD
 E[失败] --> T{发生阶段}
 T -->|网络或限流| D[保留分页和检查点，有限退避]
 T -->|中断或资产未齐| C[检查锁与日志，重放未完成部分]
 T -->|对账或摘要| A[暂停并复核上一个有效版本]
 T -->|Git| G[保留 pending.json 并核对远端 SHA]
 T -->|构建| H[中止部署，现网站保持不变]
 D --> V[再次审计]
 C --> V
 A --> V
 G --> V
 H --> V
 V -->|通过| R[人工确认后恢复]
```

- 上传失败保留 `ops/pending.json`。Git 连接恢复后执行 publish-data。若远端父提交已改变，先核对两版 manifest 和提交历史。禁止 force push，禁止用删除待上传文件解决冲突。
- 私有快照损坏时先暂停，检查 snapshots/current.json 的 previous 和对应清单，备份整个研究目录。在隔离副本中恢复同一批次的快照、日检查点、资产、候选和源文件，再运行 audit。清单包含源文件绝对路径，需核对来源。不要只回退指针。
- 公开回滚先在独立克隆中 fetch binance-state 和 obs-state，选择已验证的历史数据 SHA。执行 `git show origin/obs-state:state.json > /tmp/obs-restore.json` 和 `python3 -B scripts/prepare.py --state /tmp/obs-restore.json --binance-ref <SHA> --out _restore`。使用匹配的已审核代码。审批后在 binance-state 最新提交上用普通 revert 回退有问题的提交，核验三文件并正常推送。重建生产前复核远端，再手动触发 Pages。恢复运营前先核对本地上传基线，分支差异应由维护者审查。

## 发布审批

```mermaid
flowchart TD
 P[PR 审查与双数据分支构建] --> Q{真实增量与开机验收通过？}
 Q -->|否| H[保留旧站与暂停状态，列明缺口]
 Q -->|是| R[确认上线版本和回滚点]
 H --> S{是否单独接受旧快照发布？}
 S -->|否| W[等待来源恢复与复验]
 S -->|是| R
 R --> A{用户批准合并与生产发布？}
 A -->|否| W
 A -->|是| M[合并后按获批计划发布并验站]
 M --> B[独立判断是否启用本地无人值守任务]
```

## 2026-12-15 演练记录

下表中的模拟结果仅适用于隔离测试。候选脚本版本为 c820919，数据分支的首个可恢复版本为 9239ec4，完整 UTC 日截至 2026-12-13。PR 复验使用只读权限。自动化任务暂停，未执行生产部署。

| 场景 | 结果 | 证据范围 |
|---|---|---|
| 首次开机 | PASS | 模拟 boot ID 和检查点，测试首次执行 |
| 同次开机重复检查 | PASS | 完成后模拟调用不再请求，实机退避时返回 20 |
| 多日离线 | PARTIAL | 模拟多日缺口共用一个采集进程，真实新日受阻 |
| daemon 单独重启 | PARTIAL | 隔离重建插件调度器并观察 catch_up 和正常时隙，未重启共享 daemon |
| 网络未就绪 | PASS | 注入离线错误，次数耗尽后停止 |
| HTTP 529 | PASS | 实机 SQD 限流，已有快照与已取得分页保留，模拟退避封顶 |
| 请求预算耗尽 | PASS | 计量器及停止重试测试 |
| 进程终止 | PASS | 隔离进程中断、遗留运行状态恢复 |
| 上传失败 | PASS | 注入异常，恢复原队列并回读，未制造真实 GitHub 故障 |
| 远端冲突 | PASS | 临时裸仓库拒绝错误父版本和回退 |
| 投影不平 | PASS | 拒绝金额、日序与样本不匹配 |
| 快照损坏 | PASS | 摘要错误时终止 |
| Actions 构建失败 | PASS | [浅克隆失败](https://github.com/slowmoonship/pokemon-card-observatory/actions/runs/49459636813) 后[修复复验](https://github.com/slowmoonship/pokemon-card-observatory/actions/runs/49459750793)，未部署 |
| 旧版本恢复 | PARTIAL | 临时 Git 读取旧版本，模拟 Collector Crypt 故障后仍构建，未回滚生产 |
| 没有新增数据 | PASS | 模拟 no-new-days 和实际同版本去重 |
| 私有数据泄漏防护 | PASS | 拒绝额外字段、陌生图片来源、损坏文件并检查公开产物清单 |
| 真实整机重启 | NOT RUN | 保持共享主机运行 |
| 12 月 14 日新增完整链路 | BLOCKED | 189 个编号仅表示计数器变化，付款、Gas 和 NFT 仍待核对 |
| 正式每日发布 | NOT RUN | 等待批准，当前 main 沿用旧工作流 |
