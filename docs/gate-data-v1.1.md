# V1.1.0 GATE-DATA｜卡包核心数据与社区回购专项验收

状态：研究分支 `research/multi-pack-v1.1` 的定向验收提交；**未合并 PR #9、未部署、未修改 `main` / `binance-state` / Paseo / 生产网站**。基线正式版本仍是 `binance-v1.0.1`（main `f6aaebc`）。

本轮只回答两个玩家问题：**最可能抽到什么卡？抽完能不能回本？** 核心范围为五种 Pokémon 卡包：Bronze $28、Silver $48、Gold $88、Lucky $128、Storm $184。

## 1. 卡包映射（WP01）

| 币安展示名 | 价格 USDT | Renaiss 机器 | packId | 核验结论 |
|---|---:|---|---|---|
| Bronze | 28 | PANDORA 28 | `0xcf11308cc7c642554a781b039a63a542c2f20b36f904b5b6981d48a2f76a5f90` | 官方公开 Gacha 页面/API 与 Fair 登记、链上 Binance 渠道付款一致 |
| Silver | 48 | PANDORA 48 | `0x4de1e3c158c8630faa2db4e6c5250933188c4990ba30640a44a41eb6732d257d` | 同上 |
| Gold | 88 | PANDORA 88 Plus | `0x6c2cb6f547d4470786186cac4808dd04ef30f1eb71a94347129d20f5770fb403` | 当前 $88 公开页即 PANDORA 88 Plus；Binance 渠道 29,694 抽（77.2%），旧 PANDORA 88 v1 仅 7 抽（0.1%） |
| Lucky | 128 | BW x Renaiss 128 | `0x3ae077b5fe295582972b50943e3efd4f3110d01b1aa1ec9032e56a2579b02611` | packId/Fair 登记/Binance 渠道 98.3% 已核验；专属包公开 API 需 builder key，未绕过 |
| Storm | 184 | Pandora Pro 184 | `0x08279a1a8f3e2c9e913f736d19af3c373360e1dd53fbb07f303dd4433dba56e2` | 官方公开 Gacha 页面/API 与 Fair、链上渠道一致 |

排除：Navigator 68 / Captain 244 为 One Piece，仅保留原始研究数据；PANDORA 248 无可靠 Binance 接入证据，保留研究不纳入核心；PANDORA 88 v1 为历史机器，不再作为币安主要 Gold 卡包。

## 2. 价值口径与用户观测（WP02）

- 用户 2026-12-15 的 Binance 界面观测已单列为点时间观测，不写成永久固定值。
- 四个公开核心包的用户预期价值与 Renaiss `expectedValueInUsd`（存储的包 EV 元数据）一致；与公开 v3 页面的 `activeSetExpectedValueInUsd`（当前 active set 平均价值）是不同字段：Bronze 28.30 vs 28.64、Silver 48.00 vs 49.10、Gold 88.97 vs 89.97、Storm 188.00 vs 188.07。
- 当前最高值：Silver 480.96、Gold 879.06、Storm 6,300 与公开 live-pool 最高 BBBV 精确一致；Bronze 用户界面 280 为当前展示/取整，公开 live-pool 最高 279.04、API 顶档目录上限 280.00。
- 历史均值/中位/最高来自 Fair `valueInUsd`，是多个已完成 Set 的描述性合并；历史最高可以高于当前最高（不同 Set 形成时估值不同），不是异常。
- Lucky 未收到完整详情截图；公开 API 未返回其当前 EV/最高值，均保持未知，未编造。
- 历史统计覆盖：Bronze 1,504 Set / 383,961 卡位；Silver 1,663 / 342,759；Gold 182 / 38,128；Lucky 171 / 55,709；Storm 102 / 39,970。五包合计 860,527 卡位（全部 10 个 Fair 包合计 3,716 Set / 889,881 卡位）。

## 3. 社区回购规则（WP03）

- **BBBV（Base Buyback Value）**：Set 形成时确定，在该 Set 生命周期内固定；可以高于或低于当前 FMV。
- **当前核心包时间档位**：首小时 90%；1–24 小时 85%；24–72 小时 50%；72 小时后 Community Offer 失效，卡片交付到钱包。报价在档位边界按“首个未过期档位”计算，档位在 `expiresAt` 当秒仍有效。
- **计时起点**：抽取揭晓/解析时刻（draw resolves），不是付款提交时刻；该笔抽取适用其抽取时的包 `buybackConfig`，之后规则变更只影响新抽取。
- **付款/费用**：USDT；Binance FAQ 与公告明确 Community Offer 无 gas fee；FAQ 未提及其他 Community Offer 费用，实际到账是否扣其他费用未从订单级记录验证。
- **舍入**：官方 FAQ/docs 未给明确舍入规则；API 以 18 位小数返回 `amountInUsdt`。本研究的模型用整数精确计算（`value_minor × rate`，单位 1e-4 USD），实际报价必须读当次 offer。
- **卡包差异**：五个核心包的 90/85/50 时间窗口相同（官方 X 帖 + 四个公开包当前 `buybackConfig`）；Lucky 另有逐卡 BBBV 提升，费率窗口不变。历史有限包存在旧规则（如 24 小时 90%；CHRONO 首小时 93% / 24 小时 90%），不套用于核心包当前规则。
- **历史口径**：把当前 90/85/50 套到历史 Fair 卡池，统一标记为**当前规则历史情景复算（modeled retrospective scenario）**，不宣称是每一笔历史抽取的实际历史规则或实际到账。

来源：Binance Wallet Gacha FAQ（发布 2026-11-19，直连超时，经检索索引读取并用官方 docs 交叉核对）、Renaiss 官方 docs `gacha.md` / `get-pack` / `list-pack-contents` / `list-buybacks`、Renaiss 官方 X `@renaissCLTB` 2026-11-25 帖、Renaiss Fair 页面与 GitHub `Renaiss-Protocol/renaiss-fair`（提交 `2693a0a178b1d48a1946f4699c0d969c71bf90b4`）。

## 4. valueInUsd 与 BBBV 字段关系（WP04）

六个字段独立保存，禁止默认相等：

| 字段 | 定义 | 状态 |
|---|---|---|
| `fair_reference_value` | Fair API `valueInUsd`（整数美元分）；Set 构建时写入 Merkle Leaf，Set 内固定 | verified |
| `base_buyback_value` | BBBV 基础值（bonus 前）；非奖励包等于 Set 形成时的 `valueInUsd` | 四包 verified；Lucky 为 pre-bonus 基础值 |
| `boosted_buyback_value` | post-draw 提升后 BBBV（含 bonus） | 四包 not applicable（等于基础值）；Lucky 逐卡 unknown |
| `buyback_rate` | 时间档位费率（90/85/50） | verified |
| `quoted_buyback_amount` | BBBV × 适用费率（USDT 18 位） | 模型金额；未逐抽关联实际报价页面 |
| `actual_net_received` | 实际回购到账 USDT | unknown；无闭环真实样本 |

证据：Fair `lib/merkle.ts` 定义 `leaf = keccak256(abi.encode(tokenId, salt, valueInUsd))`；`lib/onchain.ts` 把本地 root 对比 vending machine 的 `merkleRoots(packId,setId)`。公开 Gacha pull-history 样本：Bronze 100/100、Silver 100/100、Gold 96/98 已归档（另 2 条来自尚未完成的新 Set，2 条目录价值有刷新）、Storm 99/100 的 draw BBBV 与 Fair `valueInUsd` 精确相等；公开目录前 100 条抽样有 49–73 条与历史某 Set 完全相等，差异来自同一 NFT 后续重新入池后目录 BBBV 刷新，而 Fair 的 Set 内价值保持不变。

**边界**：上述“四包 BBBV 等于 Set 形成时 Fair `valueInUsd`”是字段关系结论；实际报价页/链上到账金额仍未逐抽闭环，不能称为实际现金回本。

**BBBV 样本匹配口径限制（2026-12-15 复核）**：公开 `pull-history` 响应字段只有 `tokenId`、`name`、`tier`、`buybackBaseValueInUsd`、`buybackBonus`、`frontImageUrl`、`imageUrl`，不包含 `checkoutId`、Set ID 或其他逐笔订单关联键，因此无法把单个 pull 精确定向到某次抽取或某个历史 Set。现有验证脚本允许“同一 NFT 在任一已完成历史 Set 中的 Fair `valueInUsd` 与 draw BBBV 相等”即计为匹配样本；这只能作为字段关系支持证据，不是逐笔/逐 Set 精确关联。本轮未发现可用精确关联键，故保持现有模型口径并明确记录这一限制。

## 5. Lucky 专属机制（WP05）

- 官方确认（Renaiss X 2026-11-25；Renaiss docs 的 `buybackBonus.originalBuybackBaseValueInUSD` / `bonusBps` 字段）：符合条件的卡牌被抽出后 BBBV 增加，增加幅度因卡而异；报价使用提升后的 BBBV × 时间档位费率；90%/85%/50% 窗口不变；返回的 base/tier 金额已包含 bonus，不能重复乘提升系数。
- 官方 Medium 指南在当前网络不可直接抓取；公开 Gacha API 对 Lucky 需 builder key，未绕过。
- 社区指南（2026-12-10 更新，二手来源）称资格为名称含 “Pikachu”，档位目标区间 C +30–40%、B +20–30%、A +10–15%、S +5–10%。仅用于条件敏感性。
- **正式 Lucky 回购概率/金额保持未知**。`pack-breakeven.json` 仅保留单抽首小时 90% 条件上下界（无提升基线、档位下限、档位上限），并标注 `included_in_primary_metrics: false`；未采用范围中点作为真实金额。
- Fair `valueInUsd` 是提升前基础值，不包含抽取后的 Lucky 提升，不得把 Fair 值误当提升后 BBBV。

## 6. 真实回购记录（WP06）

- 复用旧证据：595 笔 BuybackSuccess、604 个唯一 32-byte 标识、合计 32,550.129 USDT、65 个收款方、2 笔多标识；旧窗口区块 137,374,611–137,382,611。
- 新归档 889,881 个抽取见证与 604 个标识按 `token_id`、`slot_uid`、`merkle_salt`、`randomness`、`proof`、`witness_block_hash`、`chain_tx_hash` 求交集均为 **0**；这些标识是结算键而不是 tokenId，仍缺 BW 订单映射。
- 实际回购闭环样本 **0**；不能把未匹配当作未回购。选择回购的人群有选择偏差，未来即使取得样本也不能直接外推全体玩家。
- 付款证据单独核验：25 笔定向样本（五核心包各 5 笔最新 Binance 渠道交易）回执状态 25/25、CheckoutSuccess 解码 25/25、USDT Transfer 与事件 `totalCost` 对账 25/25；全历史逐笔 Transfer 未在轮次重扫。

## 7. 回本情景（WP07）

- 仅对 BBBV 可核验的 Bronze/Silver/Gold/Storm 生成正式回购情景；Lucky 仅保留参考卡值回本与条件敏感性。
- 单抽精确枚举全部卡位；10 抽/100 抽在每个完整 Set 内不放回模拟（小包集 5,000 次/Set、大包集 2,000 次/Set），按 Set 卡位数加权，不跨 Set 拼接。随机种子 `crc32("{pack_id}:{set_id}:{draw_count}") | 1`；整数 1e-4 USD 计算。
- 100 抽为研究情景（官方 FAQ 当前单笔最多 10 包）。卡位不足 100 的 Set 不参与 100 抽模拟：Bronze 1,243/1,504、Silver 1,290/1,663；Gold 182/182、Storm 102/102、Lucky 171/171 全部 Set 参与（Gold 有效 Set 数实际聚合结果为 182，不是 102）。各 Set 数量、有效分母、排除 Set 列表见 `pack-breakeven.json`。
- 输出三档（90/85/50）× 三规模（1/10/100）：平均/中位回购、平均/中位本金回收比例、回购后达到本金概率、平均/中位盈亏、亏损时平均亏损、最高/最低回购、回购金额分布与盈亏分布。
- 参考卡值回本与回购情景回本分开：Bronze 单抽 31.15% vs 首小时情景 29.85%；Silver 50.57% vs 34.47%；Gold 44.52% vs 44.29%；Storm 19.40% vs 19.40%；Lucky 参考 36.39%，回购未知。所有回购数字均不是实际现金回本率。

## 8. 卡牌排行与真实卡面（WP08–09）

- 身份：卡牌版别 × 评级身份；历史池频率分母为各包全部已完成 Set 卡位；Binance 已匹配频率分母为各包已完成 Set 中渠道标签为 Binance Wallet 的抽取卡位（独立历史观察口径，不是当前剩余卡池概率）。
- 每包输出：最常见具体卡牌 TOP5/TOP10/完整候选榜、最高价值 TOP5/TOP10、最低价值 TOP5/TOP10、最常见宝可梦 TOP10（辅助）。
- 150 个初始展示位置按评级身份去重为 **134 张**目标卡：全部下载成功 134/134，缓存缩略图 2.4MB；均为同一 Fair 卡位标题/评级身份的真实评级卡面渲染，未用其他宝可梦卡图替代、无 AI 生成。旧 222 目录参考仅用于身份/名称核对；134 张中 14 张命中既有目录版别，120 张为标题解析临时版别（`matched_catalogue: false`），不把解析成功当作目录版别已确认。
- 中文名/原版名：以既有物种表 + TCGdex 原版名称为主；特殊训练家/形态/特典为人工复核翻译，统一标记 `partial_manual_translation` 或来源，不假称官方逐字校验。

## 9. 数据验收口径修正（WP10）

- **Merkle Root**：分三层记录。本地复算 3,716/3,716；Fair API served root 3,716/3,716；直接链上 `merkleRoots(bytes32,uint256)` 于固定区块 139,482,388 核验 **3,716/3,716** 一致（`onchain_roots.json` 留原始结果）。原“本地=API”不再混称链上承诺。
- **付款证据**：CheckoutSuccess 全量解码 491,164 笔 / 950,998 抽（事件级）；USDT Transfer 全历史未逐笔对账，定向 25 笔回执核对 25/25；独立核验付款仅限该样本。三种证据等级在 `coverage-matrix.json` 分开。
- **渠道**：共享机器全部历史卡池用于组成/价值统计；Binance Wallet 渠道付款/抽取/观察频率单独统计。Lucky 旧 53,881 全渠道口径保留，Binance 独立历史口径 54,897/55,852（98.29%，截至 2026-12-13 区块 139,198,140）——本轮全量归档到更高区块的 Lucky Binance 抽取为 55,166/56,123，两者按各自截止时间保留。
- **公开字段**：新版公开聚合移除 `buyer` 地址、首笔付款地址、`tx_hash`、原始回执/私有转储；仅保留聚合计数（如 `buyers` 数）与公开协议标识。私人本地数据库保留原始证据。
- **日期字段**：历史卡池实际抽取日期、链上付款日期、抓取日期（2026-12-15）、估值日期（unknown）、当前公开产品配置日期（2026-12-15）分开；未用抓取时间代替估值时间。

## 10. 交付文件与复现

公开 JSON 位于 `reports/multi-pack/`：

`pack-registry.json`、`official-pack-snapshots.json`、`valuation-field-audit.json`、`buyback-rules.json`、`buyback-evidence.json`、`pack-comparison.json`、`pack-breakeven.json`、`pack-card-rankings.json`、`card-image-manifest.json`、`coverage-matrix.json`。

本地验收页：`/home/alex/slowmoonship/TCGCard/multi-pack-evidence/reports/gate-data/review.html`（含三张表、两张 SVG 分布图、真实卡面、Lucky/BBBV 结论、缺口与测试信息）。

本地复现（需要本地私人证据目录 `multi-pack-evidence` 的 SQLite 与原始快照）：

```bash
python3 -B scripts/multi_pack/gate_data.py
python3 -B scripts/multi_pack/make_gate_report.py --commit "$(git rev-parse HEAD)"
python3 -m unittest tests.test_multi_pack tests.test_gate_data -v
```

数据状态统一使用 `verified` / `modeled` / `partial` / `unknown`。未知值保持 null 并注明原因，不补零；真实零值保留。
