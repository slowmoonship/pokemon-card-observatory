# V0.4.1 数据字典

六张表都是 Solana 主网最终确认交易的字段投影。金额列 `*_atoms` 以百万分之一 USDC 计。时间是 UTC。`mint` 是链上 Core NFT 地址。表内没有钱包、memo 原文、卡名、候选价档、供应商响应或参考估值。

| 数据集 | 粒度 | 纳入 | 事实来源 |
| --- | --- | --- | --- |
| `verified_gacha_payments` | 一笔付款，主键 `signature` | 成功 USDC 转账与余额变化一致，并唯一对应一笔已核验发卡 | 独立链上事实 |
| `verified_card_rewards` | 一笔发卡，主键 `signature` | 同一活动标识下付款在先，且付款签名账户与受领玩家一致 | 独立链上事实 |
| `verified_buybacks` | 一笔已配对回购，主键 `signature` | 同一玩家把同一 mint 转回原库存方，sink 的 USDC 实付与余额差核对成功 | 独立链上事实 |
| `verified_nft_cycles` | 一轮闭环，主键 `reward_signature` | 上述三笔时间与 slot 有序 | 跨事件衍生，事件本身都是链上事实 |
| `daily_verified_activity` | 一个有纳入事件的 UTC 日 | 空白日期不补零 | 由前三张事件表按日汇总 |
| `tracked_nft_registry` | 一枚至少有一次已链接发卡的 mint | 没有链接发卡的队列成员不在这张表，覆盖缺口见质量报告 | 由事件表按 mint 汇总 |

`funding` 只取 `direct` 或 `routed`。现金回收率只用直接付款且已有实付回购的循环，分母是该笔付款，未扣费用。`hold_seconds` 只存在于已配对回购。`to_next_observed_reward_seconds` 是回购到下一次**观察到**的同 mint 发卡，不是证明中间没有别的发卡。

样本框是 2026-12-03 冻结的 100 枚候选队列的前 50 个位置。选择时用过本地研究线索，正式金额只采用链上付款。观察规则是每枚 NFT 最新 12 条最终确认签名中的一页。

[Solana 交易 RPC](https://solana.com/developers/docs/rpc/http/gettransaction) · [地址签名索引](https://solana.com/developers/docs/rpc/http/getsignaturesforaddress) · [Collector Crypt 地址文档](https://docs.collectorcrypt.com/official-addresses)
