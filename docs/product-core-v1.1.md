# V1.1.0 PRODUCT-CORE｜五种宝可梦卡包核心页面

状态：研究分支 `research/multi-pack-v1.1` 的产品核心候选，**未合并 PR #9、未部署生产、未切换 `binance-state`**。基线正式版本仍为 V1.0.1（main `f6aaebc`）。

## 1. 范围

只展示五种宝可梦核心卡包，按价格从低到高：

| 币安前端名称 | 单抽价格 | 包图来源 |
|---|---:|---|
| Bronze | 28 USDT | Renaiss 官方公开 Gacha pack object 动画帧转本地 WebP |
| Silver | 48 USDT | 同上 |
| Gold | 88 USDT | 同上 |
| Lucky | 128 USDT | 未取得官方公开包装图，使用本地简洁通用卡包 SVG 图标（不伪造官方包装） |
| Storm | 184 USDT | Renaiss 官方公开 Gacha pack object 动画帧转本地 WebP |

海盗王 One Piece 卡包、体育/奖励包、测试包、活动包、未经确认的 PANDORA 248、旧版 PANDORA 88 均不展示；其研究数据保留在原证据目录，不读入网页投影。后台机器名仅出现在折叠的方法/来源说明和 `packId` 字段中。

## 2. 页面结构

- 一级导航保持：卡包统计｜宝可梦统计｜全局统计。保留呆河马 Logo、奶油色与柔和绿色视觉体系、中文/English、X 与 GitHub 入口、旧版 Collector Crypt 档案（`archive.html`）。
- 卡包统计顶部五包选择器：真实官方包装图或本地通用图标、币安实际名称、单抽价格、选中状态；URL `?lang=zh|en&pack=bronze|silver|gold|lucky|storm` 可直接访问并刷新恢复，默认 Bronze。
- 首屏左侧：最常见五张具体评级卡，默认使用 Binance Wallet 渠道已匹配历史抽取频率，独立按 `binance_observed_count` 排序；可切换全部渠道历史卡池，独立按 `historical_count` 排序并使用各自分母。显示真实评级卡面、简洁名称（缺中文用准确英文名）、评级、历史出现比例、历史参考卡值中位数。点击卡面打开放大详情（含完整卡牌身份、年份、语言、系列、卡号、双口径计数、参考值与首小时模型回购），可展开 TOP 10。
- 首屏右侧：Bronze/Silver/Gold/Storm 展示首小时 90% 回购历史情景回本概率（最醒目）、绿色/红色比例条、回购金额中位数、平均盈亏、中位盈亏，并保留说明“按完整历史卡池及当前回购规则计算，不代表实际到账”。明确标注这是全渠道历史卡池模型，不是币安渠道独立模型。
- Lucky：展示历史参考卡值达到本金的比例、已有历史参考卡值统计（中位/平均/最高）；隐藏未知的真实回购金额和概率，并用一句话说明额外提升机制尚未核实，不展示空白卡片。
- 多抽分析（默认折叠）：单抽、10 抽、100 抽研究情景；三种回购规则（首小时 90%、1–24 小时 85%、24–72 小时 50%）；展示总本金、回本概率、平均盈亏、中位盈亏；显示参与模拟的 Set/卡位数与排除 Set 数，保持原有不放回 Set 内模拟算法；100 抽注明研究情景，不是币安一次下单数量。Lucky 只展示有数据支持的参考卡值模拟。
- 卡包比较：紧凑五包表，比较单抽价格、中位参考卡值、首小时回购回本概率、首小时回购金额中位数、平均盈亏；Lucky 保留参考卡值比较但不参与回购概率排序；文案不暗示历史参考价值高于本金等于实际盈利。
- 次要统计全部默认折叠：最高/最低价值卡牌（TOP5 可展开 TOP10，按同评级身份历史中位参考值排序，历史最高单次卡值另行说明）、参考价值分布、分位数、宝可梦出现频率、档位统计、PDI、历史 Set 详情、当前官方公开快照、数据来源及统计方法。
- 宝可梦统计：卡包筛选、图鉴选择、历史出现频率（历史卡位、联名卡平分）、具体卡牌与参考价值。
- 全局统计：五个核心卡包 Binance Wallet 渠道 CheckoutSuccess 抽取数量、成功事件数、事件记录金额、每日抽取趋势、各卡包热度分布；明确金额为事件记录金额，未逐笔 USDT Transfer 对账，不是已核验实际到账。

## 3. 数据投影与图片

- 构建只读仓库内静态文件和已审核 JSON，不依赖在线服务器、AI 模型或第三方图片实时请求。`scripts/prepare.py` 新增复制 `web/core-*.json`、`web/core.js/css`、`web/assets/cards/*`、`web/assets/packs/*`，并校验无 `/home/` 绝对路径、五包顺序、图片存在、Lucky 无正式回购模型。
- `scripts/multi_pack/build_product_data.py` 从 `reports/multi-pack/*.json`、本地证据 SQLite 与已缓存的真实卡面生成 `/web/core-packs.json`、`/web/core-species.json`、`/web/core-global.json`、`/web/assets/cards/*`、`/web/assets/packs/*`，并写回：
  - `reports/multi-pack/pack-card-rankings.json`：追加 `binance_common_complete_candidate_ranking`、`binance_common_top5/top10`、`historical_common_top5/top10`，保留原 `common_*` 全渠道字段不破坏旧测试；两个排名分别独立排序。
  - `reports/multi-pack/product-card-images.json`：展示目标卡面清单共 **145** 张（复用既有 134 张缓存、来源与哈希，新增 Binance 渠道 TOP10 目标 **11** 张：Bronze 5 张、Silver 6 张；全部来自 Fair 同卡位真实评级渲染，无替代图/AI 图）。旧有 134 张中 14 张命中既有目录、120 张为标题解析临时版别；新增 11 张也沿用标题解析版别，本轮未宣称全部独立确认官方目录版别。
- 网页内全部图片路径为相对路径 `assets/cards/*` 与 `assets/packs/*`；不包含 Ubuntu 绝对路径。

## 4. 口径核对与修正

- 历史统计 / 当前官方公开快照 / 模型回购 / 历史观察频率四类口径在页面和方法说明中分开；官方快照带 `2026-12-15` 观测时间；Lucky 当前 EV/最高值/档位保持未知且不展示空指标卡。
- “币安历史抽取”与“全部渠道历史卡池”分别排序、分别使用分母；页面明确任何历史频率都不是当前剩余卡池实时抽取概率。
- 100 抽参与 Set：Bronze 1,243/1,504、Silver 1,290/1,663、Gold **182/182**（修正 `docs/gate-data-v1.1.md` 原误写 102）、Storm 102/102、Lucky 171/171。
- BBBV 样本匹配复核：公开 `pull-history` 字段只有 `tokenId/name/tier/buybackBaseValueInUsd/buybackBonus/frontImageUrl/imageUrl`，不含 `checkoutId` 或 Set ID，无法精确关联到某次抽取或某个历史 Set。保持既有模型口径（同一 NFT 在任一已完成历史 Set 中 Fair `valueInUsd` 与 draw BBBV 相等即记匹配样本），并在文档与 `valuation-field-audit.json` 记录该限制，不宣称逐笔精确关联。
- 真实回购闭环样本仍为 0；模型回购概率/金额不是实际到账。

## 5. 本地验证

```bash
python3 -B -m unittest discover -s tests -p 'test_*.py'
python3 -B scripts/prepare.py --out _site
python3 -m http.server 8769 --directory _site
```

真实 Chromium 页面验收覆盖五种卡包、中文/English、390/768/1280/1440/1920px，检查卡包切换、高频卡面、回购概率、卡图放大、排行范围切换、TOP10、连抽分析、折叠模块、比较表、宝可梦与全局页面、旧档案和金额不断行。验收后临时预览服务停止；不新增系统服务、不重启机器、不修改 Paseo 自动化任务。

## RELEASE-READY V1.1.0 增补（2026-12-16）

- 本轮仅做视觉精修、五包增量更新、候选状态与发布演练；未合并 PR #9、未部署生产、未切换 Paseo。
- 候选公开状态分支 `core-state-candidate`：`4ba9aa0877d2e1e242463de59742b0991f18c7fb`，数据版本 `v1.1.0-f543ca6d807416ae`。
- 历史统计从 3,716 Set / 889,881 卡位增量更新至 3,734 / 895,998；五包从 3,622 / 860,527 更新至 3,634 / 864,690。新增 Set 全部通过本地 Merkle 复算、Fair served root 与链上 `merkleRoots` 三层核验（3,734/3,734）。
- 卡包比较新增“首小时平均收益率”（由原始精度平均盈亏 ÷ 单抽本金计算）；移除回本概率旁排名标记；互补概率显示保证合计 100.00%；Lucky 保持未知。
- 390px 高频卡牌改为本地横向滚动（默认露出约三张至三张半），桌面保持五列；移动端比较表压缩高度且无横向溢出；删除冗余装饰文案。
- 修正全局统计口径：使用事件级 `checkout_raw` 汇总 CheckoutSuccess 事件/抽取/事件记录金额（当前五包 Binance Wallet 渠道：306,670 抽、241,300 事件、22,095,572 USDT）；此前页面数字误用了按抽展开的 `checkout` 表导致重复计权，现与事件级口径一致。
- 日期改为从真实来源派生：链上覆盖区块/日期、已完成 Set 归档时间/最新抽取日、Fair 快照采集日、官方配置观测时间、聚合生成时间分开记录；`site_published_at` 仅由真实部署记录写入，历史估值时间保持 `unknown`。固定 145 张图片 / 182 Gold Set 等旧常量保留在冻结基线测试中，新增动态测试覆盖增量、幂等、排序分母、图片更新与缺失未知值。


## RELEASE-FINAL V1.1.0 上线修正（2026-12-16）

- 每日抽取趋势为每个 UTC 日增加 `complete` / `incomplete`；尚未结束的 UTC 当日明确标记为不完整当日，页面与校验器均不将其视为完整日数据。
- `core_state.py` 推送后及幂等跳过时均重新从远端读取 SHA、manifest 与完整状态树并独立校验；`update_core.py` 幂等跳过同样验证远端状态。
- 全局统计当前口径：五包 Binance Wallet 渠道事件级 `checkout_raw` 汇总 **306,670 抽 / 241,300 事件 / 22,095,572 USDT**（事件记录金额，非逐笔 Transfer 对账）；旧重复计权数量不再传播。
- 上线修正后公开状态 `data_version=v1.1.0-8d024fe52ddc1fec`，候选分支 `core-state-candidate` commit `c216b04ad7ec83750daea2f4733e789733ac4562`；完整回归 150 项 Python 测试与 `node tests/history.mjs` 通过。
