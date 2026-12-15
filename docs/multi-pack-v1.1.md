# V1.1.0 全卡包数据补全专项 · 研究候选方法说明

状态：独立研究分支 `research/multi-pack-v1.1`，**未合并、未部署、未切换 `binance-state`**。正式网站保持 V1.0.1（main `f6aaebc` + binance-state `9239ec4`，GitHub Pages HTTP 200）。

本轮目标是以真实卡池组成、卡牌参考价值、官方/历史抽取概率与链上付款证据补齐多卡包数据；不包含新版前端设计。原始数据库、完整响应缓存、钱包/回执级明细与图片缓存只保留在 Ubuntu 本地证据目录，不进入 Git。

## 发现与范围

- 卡包登记表共 **32** 个 packId（Fair API、Renaiss Gacha、Dune 公开查询 SQL、BNB Chain CheckoutSuccess 交叉核验）。
- 链上出现 Binance Wallet 渠道标识 `0x2e62…1501` 的已确认卡包 **11** 个：Pandora Pro 184、BW x Renaiss 128、PANDORA 48、PANDORA 88 Plus、ODYSSEY 68、Reward Pack、0.1U 活动包、88U 测试包、PANDORA 28、Odyssey Pro 244、PANDORA 88。共享机器同时服务其他渠道标识；共享机器全部渠道量没有计为币安付款量。
- 其中 **7 个宝可梦卡包**具备完整可验证 Fair 历史卡池与可靠价值数据（Pandora Pro 184、PANDORA 248、BW x Renaiss 128、PANDORA 48、PANDORA 88 Plus、PANDORA 28、PANDORA 88）。
- 发现 **3 个非宝可梦 IP 卡包**并已归档，但不纳入宝可梦核心比较：ODYSSEY 68 (30 Sets)、Reward Pack (3 Sets)、Odyssey Pro 244 (25 Sets)。其中 ODYSSEY 68（68 USDT，100% Binance Wallet tag）确认了此前未识别的 68 USDT 档位实为 One Piece Card Game 卡包；Odyssey Pro 244 同样为 One Piece；Reward Pack 为体育/其他卡牌。
- 其余为限量/活动/测试/历史已下架 packId：有链上付款记录但没有 Fair 可验证历史 Set 接口，卡池组成与价值明确记为不可取得，不伪造。

### 已确认接入 Binance Wallet 的卡包

| 卡包 | packId | 类型 | 价格 USDT | 全渠道抽取 | Binance 渠道抽取 | Binance 占比 | Fair 已完成 Set | 备注 |
|---|---|---|---:|---:|---:|---:|---:|---|
| PANDORA 28 | `0xcf11308cc7c642554a781b039a63a542c2f20b36f904b5b6981d48a2f76a5f90` | perpetual | 28.0 | 384,577 | 133,102 | 34.6% | 1504 | Candidate Bronze/Silver/Gold tier mapping in Dune query 9190382 uses unit price; exact channel tags checked independently from on-chain CheckoutSuccess logs. |
| PANDORA 48 | `0x4de1e3c158c8630faa2db4e6c5250933188c4990ba30640a44a41eb6732d257d` | perpetual | 48.0 | 343,142 | 53,574 | 15.6% | 1663 | Candidate Bronze/Silver/Gold tier mapping in Dune query 9190382 uses unit price; exact channel tags checked independently from on-chain CheckoutSuccess logs. |
| PANDORA 88 Plus | `0x6c2cb6f547d4470786186cac4808dd04ef30f1eb71a94347129d20f5770fb403` | perpetual | 88.0 | 38,486 | 29,694 | 77.2% | 182 | Candidate Bronze/Silver/Gold tier mapping in Dune query 9190382 uses unit price; exact channel tags checked independently from on-chain CheckoutSuccess logs. |
| PANDORA 88 | `0xfe35d4de033fa6ffd14fb4e6a74ffef5ea2fc3ae6666a78d33c4bfb860e056fe` | perpetual | 88.0 | 6,254 | 7 | 0.1% | 22 | 历史 PANDORA 88 v1；链上仅观察到 7 次 Binance Wallet 渠道 tag (0.1%)，主要走其他渠道；不视为币安主要卡包。 |
| BW x Renaiss 128 | `0x3ae077b5fe295582972b50943e3efd4f3110d01b1aa1ec9032e56a2579b02611` | perpetual | 128.0 | 56,123 | 55,166 | 98.3% | 171 | Existing Lucky 128 machine; all historical sets 1-171 served by Fair; Binance Wallet channel tag 0x2e62... verified in on-chain logs; non-BW channel tag 0x39d376... also observed. |
| Pandora Pro 184 | `0x08279a1a8f3e2c9e913f736d19af3c373360e1dd53fbb07f303dd4433dba56e2` | perpetual | 184.0 | 40,513 | 32,338 | 79.8% | 102 |  |
| Reward Pack | `0x92c0e85bbbd9a802468abab425f971ad81e78576e772c4cffd3bde46bc6e64cc` | reward | 0.01 | 5,000 | 4,985 | 99.7% | 3 | 非宝可梦 IP（体育/其他卡牌）奖励包；链上每笔单位为 0.01 USDT（非正常售价，疑似发放/手续费），99.7% 为 Binance Wallet 渠道；不纳入宝可梦卡包价值比较。 |
| 0.1U 活动包 | `0xaf68529c85d78af9e0faad524ea6d49f7257fc41bc29961100288631358f9f0d` | promo | 0.1 | 43,757 | 39,161 | 89.5% | 0 |  |
| ODYSSEY 68 | `0x73e14bf1722b724335bae656200677e6d3c9e8b925d4977c192e4f1bdc25bb96` | perpetual | 68.0 | 8,142 | 8,140 | 100.0% | 30 | 非宝可梦 IP：Fair 卡池全部为 One Piece Card Game 卡牌；链上 CheckoutSuccess 100% 为 Binance Wallet 渠道 (0x2e62…)，确认此前 68 USDT 未识别档位为 ODYSSEY 68。 |
| 88U 测试包 | `0xba6b3411888cde36a4f3e29b06460c43fe9c2228bdedaf4372d1eb683e0b2033` | test | 88.0 | 23 | 22 | 95.7% | 0 |  |
| Odyssey Pro 244 | `0xf6a113c8bac59b7d160f6d548a038bcc346a8371dadaeb44c9d51efafd93a49b` | perpetual | 244.0 | 10,022 | 10,022 | 100.0% | 25 | 非宝可梦 IP：Fair 卡池全部为 One Piece Card Game 卡牌；链上 CheckoutSuccess 100% 为 Binance Wallet 渠道 (0x2e62…)。 |

## 数据覆盖矩阵（分指标，不合成单一完整率）

| 卡包 | 已完成 Set / 在售 | 完整组成 Set / Root 一致 | 卡位（取得/已知） | 具体卡牌已解析 | 参考价值 | 抽取见证（链上匹配） | 链上付款覆盖（全渠道） | 主要缺口 |
|---|---:|---:|---:|---:|---:|---:|---|---|
| PANDORA 28 | 1504 / 1 | 1504 / 1504 | 383,961 / 383,961 | 383,961 | 383,961 | 383,961 / 383,961 | 计数范围覆盖 100.00%；内部缺号 0；扫描高度后新增 17 | 1 在售 Set 未揭晓；参考价值原始时间缺失；物种未匹配 16,895 卡位（训练家/非宝可梦等）；未命中既有223目录 364,915 卡位 |
| PANDORA 48 | 1663 / 1 | 1663 / 1663 | 342,759 / 342,759 | 342,759 | 342,759 | 342,759 / 342,759 | 计数范围覆盖 100.00%；内部缺号 0；扫描高度后新增 2 | 1 在售 Set 未揭晓；参考价值原始时间缺失；物种未匹配 32,921 卡位（训练家/非宝可梦等）；未命中既有223目录 318,827 卡位 |
| PANDORA 88 Plus | 182 / 1 | 182 / 182 | 38,128 / 38,128 | 38,128 | 38,128 | 38,128 / 38,128 | 计数范围覆盖 100.00%；内部缺号 0；扫描高度后新增 127 | 1 在售 Set 未揭晓；参考价值原始时间缺失；物种未匹配 2,669 卡位（训练家/非宝可梦等）；未命中既有223目录 30,490 卡位 |
| PANDORA 88 | 22 / 1 | 22 / 22 | 6,114 / 6,114 | 6,114 | 6,114 | 6,114 / 6,114 | 计数范围覆盖 100.00%；内部缺号 0；扫描高度后新增 0 | 1 在售 Set 未揭晓；参考价值原始时间缺失；物种未匹配 368 卡位（训练家/非宝可梦等）；未命中既有223目录 5,663 卡位 |
| BW x Renaiss 128 | 171 / 1 | 171 / 171 | 55,709 / 55,709 | 55,709 | 55,709 | 55,709 / 55,709 | 计数范围覆盖 100.00%；内部缺号 0；扫描高度后新增 0 | 1 在售 Set 未揭晓；参考价值原始时间缺失；物种未匹配 7,195 卡位（训练家/非宝可梦等）；未命中既有223目录 25,898 卡位 |
| Pandora Pro 184 | 102 / 1 | 102 / 102 | 39,970 / 39,970 | 39,970 | 39,970 | 39,970 / 39,970 | 计数范围覆盖 100.00%；内部缺号 0；扫描高度后新增 0 | 1 在售 Set 未揭晓；参考价值原始时间缺失；物种未匹配 1,976 卡位（训练家/非宝可梦等）；未命中既有223目录 33,940 卡位 |
| PANDORA 248 | 14 / 1 | 14 / 14 | 3,082 / 3,082 | 3,082 | 3,082 | 3,082 / 3,082 | 计数范围覆盖 100.00%；内部缺号 0；扫描高度后新增 0 | 1 在售 Set 未揭晓；参考价值原始时间缺失；物种未匹配 230 卡位（训练家/非宝可梦等）；未命中既有223目录 2,885 卡位 |
| Reward Pack | 3 / 0 | 3 / 3 | 3,000 / 3,000 | 27 | 3,000 | 3,000 / 3,000 | 计数范围覆盖 100.00%；内部缺号 0；扫描高度后新增 0 | 参考价值原始时间缺失；物种未匹配 3,000 卡位（训练家/非宝可梦等）；未命中既有223目录 3,000 卡位；非宝可梦 IP，不纳入核心比较 |
| ODYSSEY 68 | 30 / 1 | 30 / 30 | 7,839 / 7,839 | 7,839 | 7,839 | 7,839 / 7,839 | 计数范围覆盖 100.00%；内部缺号 0；扫描高度后新增 11 | 1 在售 Set 未揭晓；参考价值原始时间缺失；物种未匹配 7,839 卡位（训练家/非宝可梦等）；未命中既有223目录 7,839 卡位；非宝可梦 IP，不纳入核心比较 |
| Odyssey Pro 244 | 25 / 1 | 25 / 25 | 9,319 / 9,319 | 9,319 | 9,319 | 9,319 / 9,319 | 计数范围覆盖 100.00%；内部缺号 0；扫描高度后新增 15 | 1 在售 Set 未揭晓；参考价值原始时间缺失；物种未匹配 9,319 卡位（训练家/非宝可梦等）；未命中既有223目录 9,319 卡位；非宝可梦 IP，不纳入核心比较 |

## 全卡包价值比较（WP09 核心指标）

| 卡包 | 价格 | Set 数 | 样本卡位 | 平均参考价值 | 中位 | 最高 | 价值/本金 | 单抽账面回本率 | 10抽 | 100抽 | 宝可梦种类 | 数据窗口 (UTC) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| Pandora Pro 184 | $184 | 102 | 39,970 | $188.10 | $81.00 | $6300.00 | 1.022× | 19.40% | 31.24% | 51.73% | 373 | 2026-11-26 至 2026-12-15 |
| PANDORA 248 | $248 | 14 | 3,082 | $264.48 | $216.00 | $6145.70 | 1.066× | 23.36% | 32.05% | 72.05% | 183 | 2026-08-13 至 2026-12-13 |
| BW x Renaiss 128 | $128 | 171 | 55,709 | $130.84 | $95.49 | $1275.91 | 1.022× | 36.39% | 37.09% | 60.74% | 324 | 2026-11-24 至 2026-12-15 |
| PANDORA 48 | $48 | 1663 | 342,759 | $50.56 | $48.00 | $1617.96 | 1.053× | 50.57% | 44.63% | 73.55% | 679 | 2026-08-20 至 2026-12-15 |
| PANDORA 88 Plus | $88 | 182 | 38,128 | $89.94 | $65.00 | $3407.48 | 1.022× | 44.52% | 33.53% | 63.57% | 545 | 2026-10-30 至 2026-12-15 |
| PANDORA 28 | $28 | 1504 | 383,961 | $29.16 | $24.00 | $916.55 | 1.041× | 31.15% | 38.16% | 66.33% | 656 | 2026-08-28 至 2026-12-15 |
| PANDORA 88 | $88 | 22 | 6,114 | $96.02 | $78.10 | $2640.00 | 1.091× | 36.38% | 43.88% | 83.51% | 229 | 2026-08-13 至 2026-10-30 |

> 所有多 Set 合并数值仅为描述性历史统计；参考价值为 Fair API `valueInUsd`（整数美分），没有逐卡估值时间；多抽在每个完整历史 Set 内不放回模拟（5,000 次/Set；大包集 2,000 次/Set）后按卡位数加权，不把多个 Set 当成连续卡池；账面回本 ≠ 现金回本。

## 方法与口径

- **Fair 卡池归档**：`/v1/fair/packs` → `/packs/{packId}/sets?limit=10&offset=...` → `/packs/{packId}/sets/{setId}`；3,716 个已完成 Set 全量下载（0 失败）。原始响应 gzip 保存于本地 `raw/fair/`。在售 Set 仅保存 Set ID、Merkle Root、算法与抓取时间（9 个），不公开卡位。
- **Merkle 校验**：独立实现 Keccak-256（`scripts/multi_pack/keccak.py` / `keccak.c`）；`leaf=keccak256(abi.encode(tokenId,salt,valueInUsd))`，按 OpenZeppelin SimpleMerkleTree 与 Fair 仓库 `lib/merkle.ts` 一致重算；原归档 3,716/3,716 为**本地复算 vs Fair API served root** 一致。GATE-DATA 追加直接链上 `merkleRoots(packId,setId)` 核验：固定区块 139,482,388 上 **3,716/3,716** 与本地/API 均一致，三层证据分开记录，见 `docs/gate-data-v1.1.md`。
- **卡位稳定身份**：`chain_id + proxy_contract + pack_id + set_root + slot_index`（写入 `slot_uid`）；NFT 资产全局按 `tokenId` 去重。全局独立 NFT **25,662** 枚，其中 **15,272** 枚出现在多个卡包、**37,883** 个 (token, pack) 组合在多个 Set 重复入池（同 token 同包最多 811 个 Set）；重复入池是不同抽取机会但不重复计为独立资产。
- **抽取见证**：889,881 个卡位全部有 drawInfo；按 `(pack_id, checkoutId)` 关联链上 CheckoutSuccess 逐抽日志并核对区块哈希，**889,881/889,881 匹配，0 区块哈希不符**。所有已归档 Set 完整抽完，因此已观察档位比例与卡池组成比例一致；官方当前档位概率快照作为独立列保留，不互相替代。
- **渠道归因**：共享代理 `0xd4d18607d6111c5fa2f93a4a5b2c0e28f1563f9f` 的 `CheckoutSuccess` 事件参数为 `(address indexed buyer, bytes32 indexed packId, bytes32 indexed channel, address token, uint256[] ids, uint256 totalCost)`（Sourcify 签名 + 原有 Lucky 证据）；topic3=`0x2e62…1501` 经 Dune/Bitget SQL、既有 Lucky 研究与逐笔链上付款交叉确认归为 Binance Wallet。其它 topic3 保留原值并列为其他/未归因标签，不臆造渠道名。
- **历史付款**：从部署块 109,761,507 到区块 139,462,486 按 50k 区块分页扫描全部 CheckoutSuccess 日志（595 块段，0 解码错误，491,164 笔 checkout，950,998 抽）；按 packId 分组，记录首笔、首个币安渠道付款、每日付款笔数/抽数/金额/买家去重/批量、价格调整、观察到的 ID 范围。计数器 `nextCheckoutIdPerPack` 在区块 139,465,068 查询，两者高度差约 2,582 区块，所有尾部未扫 ID 均位于已观察最大 ID 之后；已观察 1..max 范围内部缺号为 0。
- **Lucky 渠道重核**：截至 2026-12-13 区块 139,198,140，Lucky 全渠道共 55,852 抽 / 39,961 笔，其中 Binance Wallet 54,897 抽（98.29%），非币安 955 抽（950 抽 tag `0x39d3…e496` + 5 抽 tag `0x00…01`）。旧研究 53,881 “已验证见证”未按 topic3 拆分，混入全部渠道；原始研究结果保留不覆盖，修正证据单列。
- **卡牌识别**：复用既有 223 个目录版别的精确标题映射、Token 映射、1,025 物种名称/映射与 222 张目录参考卡面。新卡牌用标题解析得到临时版别键（语言:系列代码:卡号，冲突追加卡名），不把相似标题直接认定为同一目录版别；7 个宝可梦卡包卡位解析失败 0，Reward Pack（非宝可梦）2,973 卡位保留原始标题解析失败标记。
- **缺失值**：所有 Fair 卡位 `valueInUsd` 均存在（null=0，真实零值=0）；缺失字段在数据库保持 NULL，不替换为 0。参考价值原始估值时间 API 未提供，`reference_value_time_confirmed_slots=0`。

## 独立验收（WP11）

- PASS `merkle_root_all_sets_recomputed` — 3716/3716 sets root recomputed equals served/on-chain commitment
- PASS `composition_and_witnesses` — slots=889881, witnesses=889881, chain matched=889881
- PASS `witness_block_hash_no_mismatch` — unmatched/blockHash mismatch slots=0
- PASS `draw_id_namespaced_by_pack` — draw_ids reused across packs=343142; duplicate (pack_id,draw_id)=0
- PASS `nft_asset_dedupe` — global distinct NFTs=25,662; tokens in >1 pack=15,272; token-pack pairs repeated across sets=37,883; max sets same token=811
- PASS `channel_attribution_split` — all-channel draws=950,998; Binance-tag draws=366,211; non-Binance kept separate
- PASS `lucky_channel_recheck` — through 2026-12-13 block 139198140: draws=55,852; Binance=54,897 (98.29%); non-Binance=955 (original 53,881 witness count mixes all channels and is preserved separately)
- PASS `missing_values_preserved` — null value_minor slots=0; observed exact zero-value slots=0 (Fair valueInUsd is always present for archived sets; null would remain null in schema/metrics)
- PASS `historical_vs_active_separated` — completed sets table=3716; active/sealed sets stored separately=9 (root only, no lineage/slots published)
- PASS `lucky_existing_results_unbroken` — set 156: 308 slots mean=130.868864 median=99.325 ok=True; set 157: 383 slots mean=130.854804 median=95.030 ok=True; set 158: 287 slots mean=130.855122 median=85.560 ok=True
- PASS `existing_978_witnesses_reused_and_verified` — matched old witness rows=978/978; mismatches=[]
- PASS `no_internal_draw_id_gaps` — internal gaps within 1..observed max: none; trailing IDs beyond scan hi block 139462486 are due to counter at later block 139465068 and listed separately
- PASS `production_untouched` — main=f6aaebcba7ac246d7c61fbe5b6670be31798fe78; binance-state=9239ec44036e3c9d5054b621f108e877d22c45e1; site HTTP 200

## 数据边界与缺口

- 在售/未揭晓 Set 的组成与概率不可取得；Fair 仅公开已完成且可验证的 Set。
- 参考价值原始时间字段缺失；Set 结束时间仅能从链上匹配抽取的首末区块推导，未抽/未匹配 Set 可能为空。
- 其余 22 个非 Fair 卡包（限量、活动、测试、历史下架或已归档机器）没有 Fair 可验证历史卡池接口；只能登记卡包身份、链上付款热度与渠道构成，不能恢复逐 Set 卡池组成。
- 币安渠道全历史分母未知：链上计数器是机器整体编号（含全部共享渠道）；只报告币安在已观察链上抽数中的占比与币安渠道独立计数，不能除以机器总编号冒充币安覆盖率。
- 只扫描 CheckoutSuccess；未扫描 Buyback/兑换/退款等事件，不推断收入、利润、现金回本或用户数。GATE-DATA 已复用旧 595 笔 BuybackSuccess / 604 个标识，但新 889,881 个抽取见证与其交集为 0，仍无闭环真实回购样本；付款 USDT Transfer 仅完成定向 25 笔回执核对 25/25，全历史未逐笔对账。
- 未逐步重扫历史实现升级事件；复用既有 Lucky 证据（部署块 109,761,507，实现槽变更样本见既有 round3 记录），全量 CheckoutSuccess 解码 0 错误说明业务期事件布局稳定。

## GATE-DATA 定向修正（2026-12-15）

面向玩家的卡包核心数据验收见 [`docs/gate-data-v1.1.md`](gate-data-v1.1.md)。本轮修正/补充：

- 五种核心 Pokémon 卡包映射：Bronze=Pandora 28、Silver=Pandora 48、Gold=PANDORA 88 Plus、Lucky=BW x Renaiss 128、Storm=Pandora Pro 184；旧 PANDORA 88 v1 不再是币安主要 Gold 机器。
- `valueInUsd` 与 BBBV：非奖励包在 Set 形成时的基础 BBBV 等于 Fair `valueInUsd`（公开 draw-history 样本交叉核验）；Lucky 有逐卡 post-draw BBBV 提升，公开接口 builder-gated，正式回购概率保持未知，仅保留标注清楚的条件上下界；禁止将 `valueInUsd × 90%` 宣称为真实 Lucky 回购结果。
- 回本统计：仅对 BBBV 可核验的四包生成当前规则 90/85/50 × 单抽/10抽/100抽历史情景；单抽整数精确，多抽每 Set 内不放回、不跨 Set 拼接；100 抽标注研究情景并单列卡位不足 100 的排除 Set。
- 公开聚合：移除钱包/首笔付款地址、`tx_hash` 等字段；日期拆分为抽取、付款、抓取、估值（unknown）和公开配置日期。
- GATE-DATA 新增 10 份公开 JSON、核心卡牌排行与 134 张真实来源卡面缩略缓存、本地 HTML 验收页。

## 复现与恢复

本地研究证据目录：`/home/alex/slowmoonship/TCGCard/multi-pack-evidence`（原始响应、SQLite、HTML 报告、图片缓存均不提交）。

```bash
cd /home/alex/slowmoonship/TCGCard/multi-pack-evidence
# 编译 C 辅助库（当前环境已有）
gcc -O3 -shared -fPIC -o scripts/libkeccak.so scripts/keccak.c
gcc -O3 -shared -fPIC -o scripts/libsim.so scripts/sim.c
# 采集（本地锁 + 分页缓存 + 退避 + 时间上限，可中断续跑）
python3 scripts/fair_archive.py --workers 3 --time-limit 2400
python3 scripts/chain_rpc_archive.py --workers 3 --time-limit 2400
python3 scripts/day_boundaries.py --workers 4
python3 scripts/pack_counters.py
python3 scripts/build_observatory.py
python3 scripts/compute_metrics.py
python3 scripts/acceptance_check.py
python3 scripts/make_report.py
```

仓库复用脚本位于 `scripts/multi_pack/`，可用 `build_libs.sh` 编译 `libkeccak.so` / `libsim.so`；公开聚合候选位于 `reports/multi-pack/` 与 `config/multi-pack.json`。
