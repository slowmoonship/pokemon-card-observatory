# Slowbro’s Card Lab · 插画审核记录与场景清单

## 已审核的场景背景

以下素材由本次内置 ImageGen 生成，选图检查确认画面无角色、第三方卡图、标志及文字。已裁切和压缩成 WebP，并将文件逐项加入 Pages 静态白名单。素材来自本项目的生成结果。目前没有独立的再授权声明。

| 文件 | 场景与用途 |
| --- | --- |
| `research-pond.webp` | 池塘、莲叶、木质研究所与空白卡套。用于首页、卡牌旅程和研究分享图。 |
| `study-room.webp` | 研究资料、放大镜与空白卡套。用于市场观察、抽卡经济和相关分享图。 |
| `collection-room.webp` | 亚麻收藏册与空白卡槽。用于图鉴和物种分享图。 |
| `archive-room.webp` | 木质索引柜与空白资料夹。用于数据档案室。 |

## 呆河马同人插画仍待补充

2026-12-03 上线检查没有找到可公开使用的呆河马插画，也没有再提交角色生成。宝可梦角色没有因为非商业研究而自动获得公开许可。`illustrations.js` 里的 `pond`、`desk`、`album`、`archive` 继续指向下面四幅已审核场景；`fishing` 和 `sleep` 保持空值，页面不渲染破损图片。将来若有署名、原稿和允许网站公开使用的记录，再按原文件名接入。

下面仍是以后接入角色图时使用的文件名。当前站点不包含这些文件。

| 优先级 | 场景键 / 目标文件名 | 交付尺寸 | 裁切要求 |
| --- | --- | --- | --- |
| 本轮审核 | `pond` / `slowbro-pond.webp` | 1600 × 1000，8:5 | 池塘与研究所完整场景。角色居中偏右，脸和尾部贝壳保留在中央横带，检查首页超宽裁切和分享图方形裁切。 |
| 本轮审核 | `desk` / `slowbro-desk.webp` | 1440 × 960，3:2 | 书桌完整场景。角色眼睛、脸和读资料的动作放在中央横带。 |
| 后续 | `fishing` / `slowbro-fishing.webp` | 640 × 640，1:1 | 小尺寸下依然能辨认角色和钓竿。 |
| 后续 | `sleep` / `slowbro-sleep.webp` | 640 × 640，1:1 | 小尺寸下依然能辨认睡姿。 |
| 后续 | `album` / `slowbro-album.webp` | 1440 × 960，3:2 | 角色和打开的收藏册都位于中央横带。 |
| 后续 | `archive` / `slowbro-archive.webp` | 1440 × 960，3:2 | 角色和整理中的资料夹都位于中央横带。 |

审核通过后，在 `web/illustrations.js` 将对应键的值改为文件名，并在 `scripts/prepare.py` 的 `PUBLIC_FILES` 增加准确的 `assets/<文件名>`。保留现有四个 WebP。文件名映射同时驱动页面和分享图。用 `python3 -B -m unittest discover -s tests` 和 `python3 -B scripts/prepare.py --out <新的空目录>` 验证公开构建，再复查首页、市场观察和抽卡经济在 1440px、390px 的裁切与三个分享比例。角色辨识度和公开授权确认后，才将 PR 标记为可审核。

**所有场景共用 Prompt**

> Original fan illustration for a noncommercial Pokémon card field station. Depict the recognizable Pokémon Slowbro with a pink body, tan muzzle, ridged cream belly and a gray spiral Shellder attached to its tail. Illustrate it in a new composition with soft editorial gouache, matte paper grain, restrained colors and gentle daylight. No typography, logos, card scans, official art, or borrowed fan art. Apply the scene-specific direction below.

| 场景键 | 构图与使用位置 | 场景 Prompt |
| --- | --- | --- |
| `pond` | 3:2 或更宽。欢迎区、旅行日志、分享图。角色位于右侧中段，兼顾横向裁切。 | Slowbro sits in the right-middle third of a sunny pond scene, studying a drifting blank card. Include blue sky, low grass, flowering reeds and a small, distant wooden field station. |
| `desk` | 横向。市场观察、抽卡经济与相关分享图。 | Slowbro reads handwritten field notes at a low wooden research desk. A magnifying glass, abstract cards in blank sleeves and window light suggest careful observation. |
| `fishing` | 方图。等待加载、无数据提示。 | Slowbro waits quietly with a fishing rod by a grass-lined pool. A small float and two ripple rings are enough. Separate the silhouette clearly from a cream background. |
| `sleep` | 方图。延迟状态展开区。 | Sleepy Slowbro naps on a folded quilt beside the research station window. Leave a small book and a stack of field notes by the quilt. |
| `album` | 横向。图鉴及图鉴分享图。 | Slowbro gently turns the pages of a linen collector’s album, with a few abstract inserts and pastel color tabs. Use warm yellow, sage and cream. |
| `archive` | 横向。数据档案室。 | Slowbro sorts blank paper folders into a low oak archive shelf. Use a soft sky-blue wall, warm wood and honey-colored daylight. |

送审时记录生成工具或插画作者、日期、源文件、取用依据与公开许可状态。视觉审核检查角色辨识度、窄幅裁切及素材版权标识。审核通过后复验 1440px 与 390px 页面，以及 4:5、16:9、1:1 分享图。
