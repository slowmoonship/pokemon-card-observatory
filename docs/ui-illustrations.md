# Slowbro’s Card Lab · 插画审核记录与场景清单

## 已审核的场景背景

以下素材由本次内置 ImageGen 生成，选图检查确认画面无角色、第三方卡图、标志及文字。已裁切和压缩成 WebP，并将文件逐项加入 Pages 静态白名单。素材来自本项目的生成结果。目前没有独立的再授权声明。

| 文件 | 场景与用途 |
| --- | --- |
| `research-pond.webp` | 池塘、莲叶、木质研究所与空白卡套。用于首页、卡牌旅程和研究分享图。 |
| `study-room.webp` | 研究资料、放大镜与空白卡套。用于市场观察、抽卡经济和相关分享图。 |
| `collection-room.webp` | 亚麻收藏册与空白卡槽。用于图鉴和物种分享图。 |
| `archive-room.webp` | 木质索引柜与空白资料夹。用于数据档案室。 |

## 呆河马同人插画待审核

六项内置工具请求均在输出审核阶段被拒，未取得素材。`web/illustrations.js` 对应场景键，页面与分享图会读取其中相应 WebP。审核通过后，在 `web/assets/` 放入选定文件并逐个加入 `scripts/prepare.py` 白名单。内置路径遇到工具拦截时，技能提供需要 `OPENAI_API_KEY` 的 CLI 路径，须由用户明确选择。也可使用经许可的委托插画。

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
