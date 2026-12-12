# Binance Wallet × Renaiss 第一版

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

公开状态沿用 [R5 审核](renaiss-publication.md)。卡包选择面向单一已核验机器，包含三个历史 Set。合并仅用于描述性统计。源字段详见本表；所有汇总以归档时刻为版本。空值表示缺少证据或公开资格。

| 页面／指标（中文 · English） | 公式、分母、去重与来源 | 可得性及质量门槛 |
|---|---|---|
| 卡包首屏 · Pack price | 已核实单次产品定价或可分摊的实际总成本。需区分 USDT、USD、Gas 和付款人。 | 当前与对应抽取成本未知。Set 156 首个 checkout 仅验证一次 128 USDT 支付，不作单包价格。 |
| 卡包 · Species frequency | 每个已识别卡位对其 k 个去重物种各贡献 1/k；占比以已识别卡位为分母。数量另见含该物种的卡位数及全样本出现概率。 | 本地；真实 TOP/BOTTOM 仅纳入非零项，缺失覆盖另报；分摊占比和为 100%。用 `occurrence_species`，保留目录佐证或标题映射两种置信度。 |
| 卡包 · Pokémon Distribution Imbalance Index | 对分摊后概率应用归一化总变差。固定 K = SQLite 全国图鉴登记范围，未见物种补零；观察范围 K = 当前窗口中 p>0 的物种。K<2 或无映射返回为空。另报 Top 10 占比、覆盖数量、有效物种数 1/Σp²。 | 本地；多 Set 按识别卡位数合并，资产重复入池保留两次抽取机会。未知卡位排除并展示数量；固定范围、零产出数和分母随结果记录。均匀为玩家比较基准。 |
| 卡包 · Card frequency | 具体目录版别 × 已确认实体印次标签 × 评级机构/分数/等级；带未核印次标明目录级聚合。出现次数 / 全部卡位。 | 本地；未配对资产留作覆盖缺口。公开限经审核的九份档案、双 AR 占比及来源。 |
| 卡包、宝可梦 · Reference value | SQLite 冻结 USD 参考值，中位聚合上述卡组并保留 min–max；均值、P10／25／50／75／90／95 使用线性插值经验分位。直方图覆盖全部有值卡位。物种独立展示最高卡位值或相关卡位值中位数，同版同级成交单列。 | 精确数值及分布仅本地。公开同版同级成交价格尚无合格来源；评级标签非独立证书核验。参考值、成交、挂牌及回购各自独立。 |
| 卡包 · Book break-even / Cash break-even / Expected cash recovery | 分别为 P(参考值 ≥ 实际总成本)、P(净到账 ≥ 实际总成本)、E(净到账)/实际总成本。已回购人群的条件比例使用闭环样本分母。 | 本地与公开暂缺可靠成本、费用和到账闭环；各项为空。 |
| 卡包 · 10 / 100 / 1000 draws | 单 Set 均匀不放回。均值 nμ，方差 nσ²(N−n)/(N−1)，固定种子模拟总值中位数及中央 50%／90% 区间，超几何解析计算至少一次 A/S。 | 精确价值仅本地；公开为 R5 已核准的取整 A/S 概率；总投入和现金分布证据不足。1000 须具备跨 Set 顺序、补池、续抽及成本证据。 |
| 宝可梦 · Verified output / NFT count / Editions | 去重见证键 (machine, checkout)。含物种的已重放抽取次数与占比；NFT 按 (chain, contract, token) 跨 Set 去重；牌版按稳定 printing ID 去重。 | 榜单本地；公开物种有九份选例、可查看旧详情。多物种出现概率可相加超过 100%。 |
| 宝可梦 · Collecting demand and supply / Redemptions | 同版同级价格、成交频次、评级存量、发行与销毁、角色钱包持有、库存和履约时间序列。兑换比例分母为同窗口符合资格的独立 NFT；仅已确认完成的订单进入分子。 | 需要连续覆盖、独立成交、身份和订单；缺失时不展示涨跌或兑换排名。 |
| 全局 · Verified draws | 现有三 Set 根匹配及复算抽取见证；按机器和 checkout 去重；发卡、付款和批量订单分别关联。日、周、月以独立事件时间分箱。 | 公开历史 Set 计数。未覆盖全平台；缺实际事件时间，形成时间与归档时间用于标记范围。价格档未证实。 |
| 全局 · Verified fees today | 分 UTC 日、币种和实际付款方汇总网络 Gas、平台明确费用、抽卡服务费、兑换费。Gas = gasUsed × effectiveGasPrice。 | 历史只有单笔已归因付款锚点，缺完整逐笔回执及费项口径；回购价差独立。 |
| 全局 · Issuance / Active supply / Player-held NFTs | 地址角色及状态快照按资产键去重；按块高对账发行、销毁、活动、库存、托管、非平台已知账户、未知。 | 地址映射及合约事件覆盖不足；历史独立 NFT 数只代表样本。Wallet 持有要求同块 ownerOf 与地址角色齐备。 |
| 全局 · Burns / Confirmed physical redemptions | Burn 使用 NFT Transfer 至零地址，事件键为 chain+tx+log。完成兑换须有独立订单证据及可绑定 NFT，区分撤销、失败、锁定、发货与签收。 | 仅一笔跨渠道合约历史样本有 100 条 Burn 日志，早于 Binance 范围。仅以链上证据链接引用。Binance 实体兑换未知。 |

## 数据与更新

公开构建沿用 R5 版别事实和卡池研究字段，新增页面对公开候选固定使用原公开 JSON。冻结 SQLite、素材核验账本、精确分析 JSON 与含其数值的截图放本地。公开统计的时间用归档日期，不随静态部署刷新。

历史档案在许可明确后人工核对新 Set 根与见证、核对资产重入、复查允许发布的字段后更新。后续链上采集从已知 BNB Chain 支付代理、NFT 合约及已核验事件类型开始，按区块游标保存最终确认块及回滚区间，按回执去重；先拿到 checkout 到抽取及履约的可核验映射，再开放趋势。Wallet 目录和价格按真实观察归档。价值、成交和素材分别在获得使用依据后的可核验更新中接入。当前 Actions 负责 PR 校验和公开产物打包，现有 Collector Crypt 更新与其历史站沿用原流程。

## WP02 素材审核与来源

以合并范围四个榜单的前 10 与九份重点档案为起点，抽查 37 个去重目录版别，找到 26 个候选图像地址。私有素材清单记录原图及来源、身份置信度和网页展示、缓存、再分发、分享分别的使用依据。页面只用版别事实与允许的来源文字链接。现有原创物种头像沿用，遗漏物种用编号提示。

| 例子 | 版别核对 | 用法 |
|---|---|---|
| 日版豆蟋蟀 M2 082/080 | TCGdex 日语数据返回相符套组与卡号，图像字段为空；发行方提供卡面和目录页。 | 发行方文字链接。 |
| 日版花岩怪 M1L 071/063 | 发行方目录页含卡面，版别、日文名和编号与历史目录对应。 | 发行方文字链接。 |
| 英版皮卡丘＆捷克罗姆 GX Team Up 162/181 | 英文清单与 TCGdex 英文 `sm9-162` 支持版别；日语同主题版本独立。 | 英文清单文字链接。 |
| 日版喷火龙 CP6 011/087 | 目录版别已核对，NFT 实物首印状态未验证。 | 发行方目录参考，首印交易仅作比较。 |
| 简体中文与繁体中文 | TCGdex 各自有套组目录。本轮历史榜单暂无需发布的确证中文图像映射。 | 语言分别登记。 |

TCGdex 资源地址由图像字段、质量与扩展名组成。数据库许可与卡面授权独立。官方日文站要求文字链接，TCGdex 候选图像和评级实物照片暂无此站公开展示依据。未下载或再分发提供方卡图。 [TCGdex 资源文档](https://tcgdex.dev/assets) · [TCGdex 数据库](https://github.com/tcgdex/cards-database) · [日文发行方使用政策](https://www.pokemon-card.com/policy.html)

## WP05 有界链上复核

- 只读复核两个已知 BNB Chain 交易回执。Set 156 历史 checkout 付款交易在块 137374611，成功回执的 Gas 为 `gasUsed × effectiveGasPrice = 11,719,800,000,000 wei`。它只提供一个网络费用样本。 [付款锚点](https://bscscan.com/tx/0x4725f008d234398a08131c5a225bd4500c76e29d1a93823338f979592d89f79c)
- 合约销毁样本在块 79185666，100 个独立 ERC-721 Transfer 日志指向零地址。时间早于 Binance 研究范围，且缺少相应订单与履约映射。 [销毁锚点](https://bscscan.com/tx/0x8faa62ce46b2758b29560d43de310abe5e9da0178f29fe2d45abd0c360de1b17)
- 初始地址角色证据来自原链上审计。支付与承诺代理为 `0xd4d18607d6111c5fa2f93a4a5b2c0e28f1563f9f`，NFT 合约为 `0xf8646a3ca093e97bb404c3b25e675c0394dd5b30`。这两个锚点不足以认定全部库存、托管、回购或钱包角色。见证内区块哈希用于随机种子，不能直接分箱为发卡或付款时间。

## 复现

使用 Python 3 从仓库根目录运行。SQLite 与输出目录均应由操作者本地控制。替换命令中的绝对路径。

```sh
python3 -B -m unittest discover -s tests
python3 -B scripts/prepare.py --out /tmp/binance-public-preview
python3 -m http.server 8768 --bind 127.0.0.1 --directory /tmp/binance-public-preview

umask 077
python3 -B scripts/binance_analysis.py /path/to/catalogue.sqlite /tmp/binance-analysis/binance-research.json
python3 -B scripts/preview_binance.py /tmp/binance-analysis/binance-research.json /tmp/binance-local-preview
python3 -m http.server 8769 --bind 127.0.0.1 --directory /tmp/binance-local-preview
```

本地分析可选用 `--image-registry` 注入已核对的目录来源页。预览端口仅绑定回环。PR 的 Actions 产物 `public-release-candidate` 仅包含可公开的构建。
