# Telegram HTML template v3.2 Live (CR-GC-016 · display compress · 2026-09-15)

**Status:** Live  
**Depends:** CR-014/015 · Score=P+R only · CR-016  
**Patch:** 2026-09-15 市场数据置顶；去掉「仅展示 · 不进分」文案（仍只展示、不进分，合同/Audit 不变）

## 压缩核
【市场状态】= 当前位置 + 结构状态 + 最近关键分界（整卡围绕此行）

## 内部生成约束
- **COMEX VP 已删除（2026-09-24）**：卡面不出现该字段/Missing，永不回补；结构只用加密金 Derived VP
（勿印上用户卡）
- 关键价位最多 7 个（含当前）
- 昨盘远端仅进入↓/↑情景路径时才写入卡面
- Score = P+R；L 不进 Score；无 Buy/Sell
- 「市场数据」区块：仅展示、不进分（卡面不写该旁注）

## 情景树（结构递进）
↑ 第一分界 → 下一观察位 → （可选）再下一
↔ 区间 → 先看价值区内运行（勿写“已确认震荡”）
↓ 第一下方边界 → 下一 → 再下一（勿把 VAL+今低合成一条）

## 区块顺序（Live）
1. 市场数据
2. 市场状态
3. 关键价位
4. 结构
5. 本时段看什么
6. Bias
7. 事件

## Shape

<b>【节点】</b> MM-DD HH:MM CST

<b>市场数据</b>
GC … · 现货对照·xaus+gold-api … · DXY …
（现货 = `spot_display` 免费多源 median：xaus+gold-api(+swissquote)；Missing 若全不可用；不进 Bias/Score；非 OANDA）
跨所价差正常 · 冲突否（异常才展开四所）
数据质量 A|B|C|D（C 附 `· WARN`；D 附 `· 谨慎`）
（语义：仅展示、不进分 —— **勿把此句印上卡面**）

<b>市场状态</b>
…

<b>关键价位</b>（高→低）
…

<b>结构</b>
…

<b>本时段看什么</b>
↑ …
↔ …
↓ …
  …

<b>Bias</b> … · 置信 … · Score …

<b>事件</b>
… · 须真链接

## 区块顺序（Live patch 2026-09-15 msg56）
1. 市场数据（第一）
2. 市场状态
3. 关键价位
4. 结构
5. 本时段看什么
6. Bias
7. 事件
卡面标题写 `<b>市场数据</b>`，**不要**附「（仅展示 · 不进分）」；合同语义仍不进分。

## CR-GC-017 P5 DQ lamp（Marty option 1 · 2026-09-17）
- 在「市场数据」块末（或紧随其后）印一行：`数据质量 A|B|C|D`
- **C** → `数据质量 C · WARN`（Context 软警告）
- **D** → `数据质量 D · 谨慎`；合同：**「谨慎」≡ Missing**（directional Context 置信降级/Missing **仅影响置信叙事**；**不改** desk Bias/Score 数字）
- 取值：`python3 /workspace/gc-bot/scripts/cex_data_quality.py --json` → `grade` / `lamp_line`；或 `format_dq_lamp_line(grade)`
- **禁止**：改 Bias/Score 公式；把 robust median 切入 Live consensus；Buy/Sell

