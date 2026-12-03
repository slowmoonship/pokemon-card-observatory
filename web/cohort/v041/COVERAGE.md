# V0.4.1 时间覆盖

活动开始记时：2026-12-03T08:54:54Z。索引完成区间：2026-12-03T08:55:28Z 至 2026-12-03T09:08:23Z。

各数据集自己的首尾时间：

```json
{
  "verified_gacha_payments": [
    "2026-12-01T22:47:54+00:00",
    "2026-12-03T05:03:58+00:00"
  ],
  "verified_card_rewards": [
    "2026-12-01T22:47:55+00:00",
    "2026-12-03T05:03:59+00:00"
  ],
  "verified_buybacks": [
    "2026-12-01T22:48:29+00:00",
    "2026-12-03T05:05:05+00:00"
  ],
  "verified_nft_cycles": [
    "2026-12-01T22:47:54+00:00",
    "2026-12-03T05:05:05+00:00"
  ],
  "tracked_nft_registry": [
    "2026-12-01T22:47:55+00:00",
    "2026-12-03T05:03:59+00:00"
  ],
  "daily_verified_activity": [
    "2026-12-01",
    "2026-12-03"
  ]
}
```

冻结队列前 50 个位置里，前 10 个就是 V0.4 试点的同一组 NFT。每枚只核验最近 12 条最终确认签名，其中 4 枚的首页已达到 12 条上限。纳入事件时间约 2026-12-01 22:47:54+00:00 至 2026-12-03 05:05:05+00:00，各枚页面的起点并不相同。付款签名与试点重合 26/32，回购签名重合 24/29。这不是完整生命周期，也不是全市场统计。

Positions 1–10 of the frozen 50 are the same NFTs as the V0.4 pilot. Each mint contributes one page of the newest 12 finalized signatures; 4 of those pages reached the 12-row cap. Included events run about 2026-12-01 22:47:54+00:00 to 2026-12-03 05:05:05+00:00, and the pages do not share one complete start time. 26/32 payment signatures and 24/29 buyback signatures also appear in the pilot. This is neither a full lifecycle nor a market census.

另从付款账户和最多 3 个库存账户直接读取有界签名页，确认开包 29、发卡 12、回购 33，涉及 31 枚 NFT。其中 0 枚也在冻结的 50 里，31 枚不在。窗口约 2026-12-03T09:05:32Z 至 2026-12-03T09:11:08Z。这不能证明全平台完整。

空白日期没有补成 0。签名页之外的历史没有被估计。
