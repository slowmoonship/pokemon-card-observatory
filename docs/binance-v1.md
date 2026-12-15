# Binance Wallet × Renaiss 第一版

## 当前候选 · 2026-12-15

非商业粉丝项目。以[当前公开清单](renaiss-publication.md)为准，下方历次执行记录仅供追溯。运行 scripts/bw_run.sh daily-update 后先检查退出状态及资产对账，再用 release-candidate 离线重放。运行 `python3 scripts/bw_player.py EVIDENCE_ROOT CATALOGUE_DB` 重算玩家统计。复核两份投影、同一截止日和摘要后由 prepare.py 构建。真实日更阻塞时保留完整旧版，不以计数器推断付款。

## WP00 接管

| 现有成果 | 新版位置与处理 |
|---|---|
| R3 冻结 SQLite、链上根、抽取见证 | 卡包与全局统计的历史基线。只读本地库，依照公开范围生成候选。 |
| R4 评级与卡版核验、R5 九份档案 | 宝可梦页和卡包的版别来源；旧卡牌详情链接继续可用。 |
| R5 不放回模型 | 卡包 10／100 次复用同 Set 模型；1000 次缺少连续跨池规则。 |
| 收藏、市场、生命周期、下载、Collector Crypt | 页脚历史档案。保留原路由、原数据及独立发布审核。 |
| 吉祥物、已有物种头像和配色 | 复用现有画面与使用记录，保持原图范围。 |
| GitHub Pages、公开字段白名单和 Actions | 复用静态构建与 PR 预览产物。历史归档只按获准批次更新。 |

Ubuntu 工作树有既有未跟踪研究文件。候选基于 PR #6 的 `fda399dc` 独立开发；PR #6 开放且为草稿，保留作为 R5 历史。以新候选提交审核。公开历史覆盖为 978 个卡位及已复算见证。身份配对、跨池去重等精确核验结果见本地验收记录。数据冻结日期为 2026-12-06 UTC。

## 指标字典与可得性

公开范围见 [逐项审核](renaiss-publication.md)。卡包选择面向单一已核验机器，包含三个历史 Set。合并仅用于描述性统计。源字段详见本表；所有汇总以归档时刻为版本。空值表示缺少证据或公开资格。

| 页面／指标（中文 · English） | 公式、分母、去重与来源 | 可得性及质量门槛 |
|---|---|---|
| 卡包首屏 · Pack price | 已核实单次产品定价或可分摊的实际总成本。需区分 USDT、USD、Gas 和付款人。 | 三个历史 Set 的每次付款均为 128 USDT。当前售价与玩家总成本未知。 |
| 卡包 · Species frequency | 每个已识别卡位对其 k 个去重物种各贡献 1/k；占比以已识别卡位为分母。数量另见含该物种的卡位数及全样本出现概率。 | 公开各窗口前后十名。真实 TOP/BOTTOM 仅纳入非零项，缺失覆盖另报；分摊占比和为 100%。用 `occurrence_species`，保留目录佐证或标题映射两种置信度。 |
| 卡包 · Pokémon Distribution Imbalance Index | 对分摊后概率应用归一化总变差。固定 K = SQLite 全国图鉴登记范围，未见物种补零；观察范围 K = 当前窗口中 p>0 的物种。K<2 或无映射返回为空。另报 Top 10 占比、覆盖数量、有效物种数 1/Σp²。 | 公开两个 PDI 和集中度。多 Set 按识别卡位数合并，资产重复入池保留两次抽取机会。未知卡位排除并展示数量；固定范围、零产出数和分母随结果记录。均匀为玩家比较基准。 |
| 卡包 · Card frequency | 具体目录版别 × 已确认实体印次标签 × 评级机构/分数/等级；带未核印次标明目录级聚合。出现次数 / 全部卡位。 | 公开各范围最高与最低非零各十项，卡号与评级同列。未配对资产保留在分母。支持展开全部已识别组。 |
| 卡包、宝可梦 · Reference value | SQLite 冻结 USD 参考值，中位聚合上述卡组并保留 min–max；均值、P10／25／50／75／90／95 使用线性插值经验分位。直方图覆盖全部有值卡位。物种独立展示最高卡位值或相关卡位值中位数，同版同级成交单列。 | 公开金额、价值榜、直方图。独立成交仅有 CP6 两笔；评级标签非独立证书核验。参考值、成交、挂牌及回购各自独立。 |
| 卡包 · Book break-even / Cash break-even / Expected cash recovery | 分别为 P(参考值 ≥ 实际总成本)、P(净到账 ≥ 实际总成本)、E(净到账)/实际总成本。已回购人群的条件比例使用闭环样本分母。 | 公开按每抽本金与冻结值作名义平价情景。参考值缺时间戳，现金指标未知。 |
| 卡包 · 10 / 100 / 1000 draws | 单 Set 均匀不放回。均值 nμ，方差 nσ²(N−n)/(N−1)，固定种子模拟总值中位数及中央 50%／90% 区间，超几何解析计算至少一次 A/S。 | 公开每池每种抽数 20,000 次模拟与未达标平均差额。合并页仅并列多抽结果。现金分布未知。1000 须具备跨 Set 顺序、补池、续抽及成本证据。 |
| 宝可梦 · Verified output / NFT count / Editions | 去重见证键 (machine, checkout)。含物种的已重放抽取次数与占比；NFT 按 (chain, contract, token) 跨 Set 去重；牌版按稳定 printing ID 去重。 | 公开完整榜单及物种详情。多物种出现概率可相加超过 100%。 |
| 宝可梦 · Collecting demand and supply / Redemptions | 同版同级价格、成交频次、评级存量、发行与销毁、角色钱包持有、库存和履约时间序列。兑换比例分母为同窗口符合资格的独立 NFT；仅已确认完成的订单进入分子。 | 需要连续覆盖、独立成交、身份和订单；缺失时不展示涨跌或兑换排名。 |
| 全局 · Verified draws | 现有三 Set 根匹配及复算抽取见证；按机器和 checkout 去重；发卡、付款和批量订单分别关联。日、周、月以独立事件时间分箱。 | 公开全历史已核付费抽取、每日付款笔数及三个 Set 见证数。抽取窗口和历史样本有重叠。 |
| 全局 · Verified fees today | 分 UTC 日、币种和实际付款方汇总网络 Gas、平台明确费用、抽卡服务费、兑换费。Gas = gasUsed × effectiveGasPrice。 | 公开窗口付款交易 Gas。今日、最终承担人和其他费项待核。 |
| 全局 · Issuance / Active supply / Player-held NFTs | 地址角色及状态快照按资产键去重；按块高对账发行、销毁、活动、库存、托管、非平台已知账户、未知。 | 公开同块合约总量和样本地址特征。Wallet 持有要求同块 ownerOf 与地址角色齐备。 |
| 全局 · Burns / Confirmed physical redemptions | Burn 使用 NFT Transfer 至零地址，事件键为 chain+tx+log。完成兑换须有独立订单证据及可绑定 NFT，区分撤销、失败、锁定、发货与签收。 | 公开合约连续完整窗口发行、销毁和总量变化。Binance 实体兑换未知。 |

分摊后，PDI = 100 × 0.5 × Σ|pᵢ − 1/K| ÷ (1 − 1/K)。合并 978 个卡位中识别 861 个，余下 117 个未进入物种分摊。固定范围 1,025 种时为 84.04，已观察 166 种时为 51.38。前十种共占约 52.56%，有效物种数 17.3。PDI 不作公平性评价。物种并列按图鉴编号，卡牌并列按冻结目录分组顺序。

四档相对价值以所选窗口全部卡位的冻结参考值均值为单位。分界为 0.75、1、1.5 倍，界点归右档。各档独立四舍五入，比例和可能偏离 100%。合并结果依次为 56%、8%、28%、8%。均值受少数高值卡位影响，有约 64% 的卡位低于均值。

## WP02 素材审核与来源

初审 37 个版别中的 26 条已有图像地址均可解码。继续检查 223 个目录版别，201 个日文、22 个英文，全部取得可解码的候选图。合并和单池的频率、价值四榜共涉及 70 个去重版别。可访问性仅代表核查时的状态。

按语言、系列、编号、名称交叉核对，再单列年份冲突、闪面、首印和评级核验状态。候选均属于目录参考卡面。日版喷火龙 CP6 011/087 首印、刺龙王 E3 042 闪面与印记、皮卡丘 208/S-P 评级年份冲突仍需实物核查。没有可据以认定某枚 NFT 实物照片的材料。已匹配卡面可放大查看来源与画师。受限来源仅链接。详见[公开范围](renaiss-publication.md)。

## WP05 BNB Chain 事件字典

以下为 chain ID 56 实测日志布局。字段含义限于已核验的交易形态。区块时间用 UTC，事件先按链、交易哈希、logIndex 去重。

| 事件 | 识别规则 | 输出边界 |
|---|---|---|
| 付款与批量抽取 | [代理](https://bscscan.com/address/0xd4d18607d6111c5fa2f93a4a5b2c0e28f1563f9f) 的 topic0 为 `0xd316cbf877f67321c8b602d7d52e44a8db95db232743952de19656b67ccbb419`。topic1 为扣款地址，topic2 必须是下列机器 ID，topic3 保留未解。data 按 32 字节拆为币种、偏移 96、总额、数量 n、n 个编号。 | 成功交易且实际转账相符才纳入。按机器和编号去重，n>1 记批量。独立发卡或签收另需证据。 |
| 实际扣款 | USDT `0x55d398326f99059ff775485246999027b3197955` Transfer。同笔按扣款方汇总转入代理的金额，与付款事件逐一对账，18 位小数。 | 总额除以批次数量。只归该机器。 |
| 网络 Gas | 成功付款交易 gasUsed × effectiveGasPrice，每个交易哈希仅计一次。 | 以 wei 求和，除以 10¹⁸ 得 BNB。发送方和扣款方均不同，最终承担人未知。 |
| 合约发行、销毁 | [NFT 合约](https://bscscan.com/address/0xf8646a3ca093e97bb404c3b25e675c0394dd5b30) 4 个 topics 的 Transfer，from 为零计发行，to 为零计销毁。 | 跨渠道。核验每日 totalSupply 差额。缺创世以来完整历史，不报累计发行。 |
| 持有与兑换 | 在同一已确认块读 ownerOf、balanceOf、totalSupply 和 eth_getCode。 | 持有人角色需独立证据。只有可关联订单、NFT 和完成状态的记录才确认兑换，剔除重复、撤销和失败。 |

机器 BW × Renaiss 128 的 ID 为 `0x3ae077b5fe295582972b50943e3efd4f3110d01b1aa1ec9032e56a2579b02611`。[单次付款](https://bscscan.com/tx/0x4725f008d234398a08131c5a225bd4500c76e29d1a93823338f979592d89f79c) · [十连付款，编号 50446–50455](https://bscscan.com/tx/0x78dd379d4a0ff3f56b08543189bbd33ea8227bd800ea5a36b11db37dcd12b483) · [Fair 编号语义](https://github.com/Renaiss-Protocol/renaiss-fair/blob/2693a0a178b1d48a1946f4699c0d969c71bf90b4/apps/web/lib/api/renaiss/verify/get-rip.ts) · [更早的合约销毁样本，排除在本窗口外](https://bscscan.com/tx/0x8faa62ce46b2758b29560d43de310abe5e9da0178f29fe2d45abd0c360de1b17)

## 第二轮七日基线

2026-12-04 00:00 至 12-11 00:00 UTC，含起点、不含终点。第一行是首个连续 24 小时。前四个统计列只涵盖该机器，最后三列涵盖整个 NFT 合约。

| UTC 日 | 区块，含两端 | 付款笔数 | 批量笔数 | 付费抽取 | 付款 Gas (wei) | 发行 | 销毁 | 日末供应量 |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| 2026-12-04 | 137281299–137471266 | 686 | 56 | 841 | 8444288233314710 | 188 | 21 | 27638 |
| 2026-12-05 | 137471267–137663164 | 489 | 75 | 748 | 5805379616609616 | 644 | 3 | 28279 |
| 2026-12-06 | 137663165–137855100 | 419 | 64 | 626 | 5092216747737770 | 0 | 0 | 28279 |
| 2026-12-07 | 137855101–138047026 | 369 | 65 | 569 | 4381232095004538 | 2741 | 1 | 31019 |
| 2026-12-08 | 138047027–138238898 | 324 | 29 | 407 | 3896553279545706 | 590 | 28 | 31581 |
| 2026-12-09 | 138238899–138430779 | 307 | 23 | 421 | 3688411197316292 | 0 | 16 | 31565 |
| 2026-12-10 | 138430780–138622651 | 499 | 26 | 672 | 6661318056597618 | 7 | 23 | 31549 |
| 合计 | 7 天 | 3093 | 338 | 4284 | 37969399226126250 | 4170 | 92 | 31549 |

通过 [SQD](https://portal.sqd.dev/datasets/binance-mainnet/stream) 限定合约和事件，按已返回的末块加一续查。遇到 529 重试，拒绝与已知锚点冲突的空响应。逐日首尾区块连续，编号 50140–54423 无重号或断号。用 bsc-dataseed.bnbchain.org 复查每天首笔、最大批次之一、末笔共 21 份回执，并核对 7 组 UTC 首尾和相邻区块时间。抽查有别于全量独立复核。通过 bsc.api.pocket.network 读取 8 个边界供应量，期初 27471，逐日余额变化与发行减销毁差额均为零。

首日扣款 107648 USDT，七日扣款 548352 USDT。按编号及区块哈希，Set 156、157、158 分别匹配 308、383、287 条见证，合计 978 条，均包含在 4284 次中。三个 Set 每次历史扣款均为 128 USDT。其余编号只有付款口径。未推断在售目录、其他机器或全平台规模。

## 第三轮 · 2026-12-13

[首个 Set 根](https://bscscan.com/tx/0x9b8d8bb070dae598c8ff5540c46113ff3c85adcec0765b95e4cd07e5d29d3619) 见于 2026-11-24 19:31:54 UTC。[首笔成功付款](https://bscscan.com/tx/0xfcd422e7d53b96d64628b9debf8a8eb8deed2d0e183065706b1e325c8836910d) 位于块 135519662，19:34:16 UTC。当天五笔均实扣 128 USDT，早于[上线公告](https://www.binance.com/en/support/announcement/detail/2b449d3743ee48e7b7a60d987a6a22d4)，是否测试未知。代理部署于 109761507。未找到独立 Pack 创建事件。20 个日界及首根首笔的实现槽一致，日内升级与完整历史仍待核。

nextCheckoutIdPerPack 以 UTC 午夜前最后块为准。首笔编号 1，初始值 0 要按 1 处理。至 12-12 末指针 55384，累计增加 55383 个编号。号码增量包含付款窗口，不可相加。11-25 至 12-02 未纳入逐日付款表，历史数据源限流。未知是否有后续退款、失败尝试或每个编号均有发卡。仅以本机器成功 Checkout 为起点对同笔 USDT 转账，不覆盖所有入账。

| UTC | 区块 | 付款 | 批量 | 抽取 | Gas wei | 发行 | 销毁 | 期末供应 |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| 12-03 | 137090207–137281298 | 874 | 119 | 1312 | 10335575103586724 | 0 | 0 | 27471 |
| 12-11 | 138622652–138814494 | 373 | 21 | 427 | 4459338640824420 | 267 | 0 | 31816 |
| 12-12 | 138814495–139006290 | 336 | 28 | 533 | 4154423409538816 | 0 | 0 | 31816 |
| 12-03 至 12-12 | 连续十日 | 4676 | 506 | 6556 | 56918736380076210 | 4437 | 92 | 31816 |

十日计 1127 个独立扣款账户，100 个交易发起方，两个集合无交集。每笔付款有一个 Checkout。按逐日首笔、最大批次与末笔抽查回执。839168 USDT 为扣款本金。网络 Gas 只计一次，均摊分母为实际付费抽数。按[官方活动](https://www.binance.com/en/support/announcement/detail/90c242c3c6ae43aa923ddb6ab370868f)，12-04 06:00 UTC 起至 2027-01-31 06:00 UTC 符合条件的币安钱包开包免用户 Gas。不能凭机器 ID 认定每笔交易的最终承担方。本机另用 [Coinbase Exchange](https://docs.cdp.coinbase.com/api-reference/exchange-api/rest-api/products/get-product-candles) BNB-USD 每日 UTC 收盘价估算网络费用。

共享 ERC-721 按 tokenByIndex 枚举，块 139006290 同块读取 31816 个 ownerOf，按 1337 个地址复查 balanceOf。按 inventory() 与 nftAddress() 交叉识别库存合约 26663 枚，兑换合约 54 枚，5099 枚未归类。仅 Set 156–158 样本含 941 枚，其中 929 枚在库存，5 枚在兑换合约，7 枚未归类。5 枚申请的申请人均与原付款人不同。窗口内未见重铸，部署以来总发行、迁移与重复使用仍未知。

共享合约十日内 41 笔 RedemptionRequested 涉及 142 枚。按订单键及 Token ID 关联，89 枚已调拨，1 枚取消，52 枚窗口内未见结果。另有 3 枚调拨及 1 枚取消的申请在窗口内未匹配。92 枚 Burn 各有独立 VaultDispatchedForRedemptionV2 记录。费用按 RedemptionFeeCollected 与同笔 USDT 转账核对，共 859840000000000000021 最小单位，其中 21 笔仅为一个最小单位。无物流签收证据。[官方兑换说明](https://www.binance.com/en/support/faq/detail/5e588783e64b47f387903d14485a7376)

[报价说明](https://www.binance.com/en/support/faq/detail/af510e3b056d47df8eaf78de98d0abbb) 规定 72 小时要约。共享代理在 137374611–137382611 的 595 笔 BuybackSuccess 按交易、收款方、币种及金额匹配 32550.129 USDT。604 个标识中没有直接匹配活跃 NFT 或十日变动 Token ID 的记录，缺 BW 订单映射。例见[多标识出款](https://bscscan.com/tx/0xc1637481e039fba14454c302582d1e170ce4a45364d4eb80ade3a9addc0d6ce6)。现金回本与条件比例均未知。

## 手动更新与复现

Python 3，在线归档另需 requests。输出置于仓库外。更新时保留原始起点并推进末日。归档使用 64 块确认、末块哈希校验、分页缓存、重组重新定位、独立 RPC 抽样与每日对账。重复执行写入差分。原始响应只保存在本机。核对新增窗口的资产、计数器和字段后才可单独调整公开摘要。公开构建锁定内容哈希，Actions 按提交一次性生成独立候选。失败保留前一版本。

```sh
umask 077
python3 -B -m unittest discover -s tests
python3 scripts/bw_archive.py "$CACHE" 2026-12-03 2026-12-12 --catalogue "$DB" --online
python3 scripts/bw_counters.py "$CACHE/summary.json" 2026-11-24
python3 scripts/bw_fx.py "$CACHE/summary.json" "$CACHE/fx.json"
python3 scripts/bw_projection.py "$CACHE/summary.json" "$CACHE/review.json"
python3 scripts/bw_assets.py --help
python3 scripts/prepare.py --out "$OUT/public"
python3 scripts/bw_cards.py "$DB" "$BASELINE" "$OUT/cards" --latest "$SNAPSHOT"
python3 scripts/bw_private.py "$OUT/cards" "$ASSETS" "$CACHE/fx.json" "$OUT/combined"
python3 scripts/preview_binance.py "$OUT/combined/binance-research.json" "$OUT/local"
python3 scripts/bw_preview.py start public "$OUT"
```

CACHE 为私有归档目录，DB 为 SQLite，BASELINE 为原七日归档及身份资料目录，ASSETS 为同一窗口已核验的事件索引、角色与回执目录，SNAPSHOT 为已确认的持有快照，OUT 为新目录。启动命令在前台运行。public 对应 8792，local 对应 8793。用同目录同角色的 status 和 stop 检查及停止。只绑定回环。

建议批准后每日 02:00 UTC 更新前一完整日链上事件和资产状态，每周核对同块持有。页面落后两个完整日提示陈旧。历史 Set、身份及卡样仅按授权批次复核。价格与评级按来源许可和时间戳独立入库。本轮保留 Collector Crypt 原机制，不启用新增生产调度。

## 2026-12-13 UTC 增量复核 · Updated coverage

12 月 13 日区块 139006291–139198140，新增 213 笔付款，含 52 笔批量、469 抽、60032 USDT、2721028529058262 wei 网络 Gas。连续完整窗口为 12 月 3–13 日。日末指针 55853。第九轮复核后，全期 55852 个编号中 53881 个已核验付款，1971 个仍缺付款证据，公告前 5 笔单列。11 月 25 日至 12 月 2 日仍有缺号。付款只说明链上扣款，不能直接推导平台收入。

以前一日全量枚举为起点重放转移，发行 292 枚、销毁 3 枚，核对总供应 32105 与库存 26892。941 枚历史样本中库存 927、兑换合约 4、其他持有 9、同订单调拨销毁 1。观察到离库的 14 枚中未见回流。共享窗口 145 枚申请，92 枚匹配调拨，1 枚取消，52 枚未见结果。链上调拨无法证明实物送达。

The complete payment window runs from Dec 3 through Dec 13 UTC. Earlier dates have partial evidence. Five pre-announcement payments are reported separately. Ownership uses the previous enumeration plus transfer replay and balance checks. Dispatch requires both an order and a token match. Delivery remains unverified.

## 付款证据与构建边界 / Evidence and build scope

按冻结清单逐交易重放。原始回执和区块内交易字段分列，同一抽取只计一次。辅助材料与待核记录不能自动升级为已付款。未解释编号不估算金额。独立离线复核与链上抽查是验证方式，不能相加。早期 C15 仅检查部分日志，未命中不代表原始证据缺失。公开构建还排除角色图、物种图、真实卡面及参考价值分箱。目录文字与链上汇总仍需人工审批。

Frozen replay distinguishes receipts from embedded transaction fields. Auxiliary or pending records alone cannot establish payment. Unexplained IDs have no inferred price. Offline reviews and live spot checks overlap these sources. The public candidate omits character art, portraits, card faces and value bins. Publication still requires review.
