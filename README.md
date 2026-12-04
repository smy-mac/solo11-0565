# 浮隙：双浮体消浪与重系泊演练台

使用 Python 3.11+ 标准库和 SQLite。运行环境完全离线。参数和判据都来自虚构教学模型，适用于合成场景演练。

## 快速开始

在仓库根目录执行。首次测量会得到 A 断面 `Q=7/4`、`AMPLITUDE_LIMIT`，B 断面通过。调回后，当前屏护为 `PENDING`。第二次测量得到 `SHIELDED`，A 的 `Q=0`。

```sh
work=$(mktemp -d)
db="$work/floatgap.sqlite"
python3 -B -m floatgap --db "$db" init
python3 -B -m floatgap --db "$db" load --input fixtures/load-joint.json
python3 -B -m floatgap --db "$db" hull transfer --input fixtures/transfer-right.json
python3 -B -m floatgap --db "$db" joint step --input fixtures/tick-zero.json
python3 -B -m floatgap --db "$db" hull transfer --input fixtures/transfer-left.json
python3 -B -m floatgap --db "$db" show --scene lesson
python3 -B -m floatgap --db "$db" joint step --input fixtures/tick-one.json
python3 -B -m floatgap --db "$db" show --scene lesson --version 3
python3 -B -m floatgap --db "$db" show --scene lesson --ledger --version 3
python3 -B -m floatgap --db "$db" audit --scene lesson
```

全套演练在临时库运行。输出包含输入、回执、复开快照及审计结果。甲包含居中与偏载复测，乙包含开口、封堵、排水及中断重试，丙包含拖锚、磨断、重系泊与重接。独立台架有居中、偏载、开放排水拒绝、幅值通过与超限、拖移及失锚对照。

```sh
python3 -B -m floatgap demo --case all
python3 -B scripts/recalculate.py
python3 -B -m unittest discover -s tests -v
```

## 命令和输入字段

`--db PATH` 放在命令前。写操作通过 `--input FILE` 读 UTF-8 JSON。每个写请求包含 `scene`、`request` 和预期 `version`。标识是 1 至 64 个 ASCII 字母、数字、下划线或连字符。成功装载取预期版本 0，返回版本 1。成功写操作加一个版本，只有步操作推进拍号。`wave revise` 在下一拍生效，同拍取最后提交的修订。

| 命令 | 额外 JSON 字段 | 适用模式 |
|---|---|---|
| `load` | `mode` 取 `joint`、`hull`、`moor`、`chamber`。联合模式加 `waves` | 新场景 |
| `wave revise` | `waves` 为 `A,B` 各一组 `{H,p}`，整数 `H=0..2`、`p=0..3` | 联合 |
| `joint step` | `tick` | 联合 |
| `hull step` | `tick,h` | 浮体 |
| `moor step` | `tick,A,B`，每个单元对象均含 `x,h` | 系泊 |
| `chamber step` | `tick,h,z,r` | 消浪 |
| `hull transfer` | `unit,source,amount`，来源舱为 `BL` 或 `BR` | 联合、浮体 |
| `hull breach` | `unit` | 联合、浮体 |
| `hull seal` | `unit,generation,evidence` | 联合、浮体 |
| `hull drain` | `unit,generation,evidence,amount` | 联合、浮体 |
| `moor remoor` | `unit,generation,evidence,frame` | 联合、系泊 |
| `moor rejoin` | `generation,evidence,frame` | 联合、系泊 |

`unit` 为 `A` 或 `B`，单体浮体台用 `A`。`frame` 是最近物理帧的版本，连续维修可以引用同一个物理帧。`generation` 是当前破口、链锚组合或连接件的代次。成功操作后该证据 ID 在场景中占用。

`show --scene ID` 给出期初、余额、最近物理帧和当前结论。`hull show`、`moor show`、`chamber show` 可查询各自台架或联合场景，`--version N` 取该版本的旧物理帧。`show --scene ID --ledger` 列出分录，可加 `--version N` 定位来源。`audit --scene ID` 以只读方式打开源库，在独立临时库重放成功事件，比较分录、帧、证据、成功回执及最终状态。差异给出 `event,entity,field`。SQLite 模式版本为 1。

## 单位、计算和边界

一拍一模拟秒，拍号为 `0..255`，每拍对应 `[t,t+1)`。`h,z,x,D,a` 用 m，`r` 是有符号横摇代理角度。`BL,BR,L,C,I,O,E` 用 L，`v,V` 用 L/拍。`T,f,J` 用 N，`w` 用磨耗点，`Q` 用等效波高 m。外部精确量为整数或 `n/d`，约分前 `|n|≤4096`、`0<d≤256`。台架 `h` 必须是 `[-2,2]` 的整数，`x` 在 `[-4,4]`，`z` 在 `[-3/2,1]`，`r` 在 `[-6,6]`。内部用 `Fraction`，输出整数或约分后的分数文本。

1. 联合波高 `h=H·[1,0,-1,0][(tick+p) mod 4]`。读步初状态，开放破口进水 `I=min(2-L,max(0,h+z旧))`，结算 `L'=L+I`。吃水 `D=(2+BL+BR+L')/2`，升沉 `z'=(h-(D-2))/2`，横摇 `r'=(h+BR-BL+L')/(2-L'/2)`。浮体台令旧反馈为零。压载总量恒为 2，满舱 2，各舱余量和破口条件均满足才转移。
2. `x'=h-clamp(f旧,-2,2)/2±J旧/2`，A 取正，B 取负。系泊台直接用输入位移。连接试载 `Jtrial=xB'-xA'`，已连接且绝对值超过 2 时开放。开放反馈为零，开放期间仍记试载。
3. 在役链用 `d=x'-a旧`、`e=max(0,abs(d)-1)`、`T=2e`，`w'=w+T/2`。张力达到 2 时锚沿 `sign(d)` 移动 1 m。磨耗达到 3 或新锚位绝对值达到 2 时锁存失效，两原因可并发。反馈是 `sign(d)·T`，失效时为零。新失效有一次脉冲 `F=1`，后续失效链零张力、零反馈并冻结锚位和磨耗。
4. 腔振 `V=v旧/2+h+z'-(C旧-1)`，`raw=C旧+V`，`O=max(0,raw-2)`，`E=max(0,-raw)`，`C'=clamp(raw,0,2)`。有截断时 `v'=0`，否则 `v'=V`，包括恰达边界。守恒式为 `C'-C旧=V-O+E`。`Q=max(0,abs(h)-abs(C'-1)/2)+O+abs(r')/2+F`。独立消浪台用输入浮态且 `F=0`。
5. 断面原因依次为 `AMPLITUDE_LIMIT`（`Q>3/2`）、`ROLL_LIMIT`（`abs(r')≥2`）、`BREACH_OPEN`、`FLOOD_WATER`、`CHAIN_FAILED`。联合屏护把 A、B 的原因按顺序合并，连接开放时追加 `CONNECTION_OPEN`。独立消浪报告仅有自身断面判据。维修或改配后要走一拍才重新得到当前物理结论。

封堵保留积水，排水要求当前已封堵的代次且排量为正、余额足够。重系泊要求失效链或漂移锚、最新帧单侧 `h=0`，按原位移试张 `2·max(0,abs(x)-1)<2`。重接要求连接开放、最新帧双侧 `h=0`、当前双链在役，且帧中两体距离差绝对值至多 2。维修更新设备代次，保留旧帧和水账。

## 回执和重试

`ok:true` 表示成功写入，受损物理帧和屏护失败是有效结果。普通业务拒绝返回 `ok:false` 及 `code`，保留回执，版本和拍号保持原值。重发同请求及相同 JSON 内容返回原回执，键序和空白可变化。改内容需使用新请求 ID。`BUSY` 可用原键重试。

| 代码 | 含义 |
|---|---|
| `REQUEST_CONFLICT`、`RECEIPT_LIMIT` | 请求键异文、已达 4096 条回执 |
| `VERSION_CONFLICT`、`TICK_CONFLICT`、`GENERATION_CONFLICT` | 版本、拍号或设备代次过期 |
| `STALE_FRAME`、`EVIDENCE_USED` | 维修引用未指向最近帧、证据已用 |
| `MODE_FORBIDDEN`、`SCENE_UNKNOWN`、`SCENE_EXISTS`、`FRAME_UNKNOWN` | 模式或引用不符 |
| `INVALID_FIELDS`、`INVALID_INTEGER`、`INVALID_NUMBER`、`INVALID_QUANTITY`、`INVALID_ID`、`QUANTITY_RANGE`、`DUPLICATE_KEY` | JSON 结构、类型、精度、标识或范围错误 |
| `INVALID_MODE`、`INVALID_UNIT`、`INVALID_TANK` | 模式、单元或来源舱错误 |
| `ZERO_TRANSFER`、`TRANSFER_BLOCKED`、`BALLAST_CAPACITY`、`BREACH_BLOCKED`、`NOT_OPEN`、`NOT_SEALED`、`DRAIN_RANGE` | 调舱、破口、封堵或排水条件不符 |
| `REMOOR_INELIGIBLE`、`NONZERO_WAVE`、`PROOF_TENSION`、`CHAIN_FAILED`、`REJOIN_GEOMETRY` | 维修资格或试载条件不符 |
| `AUDIT_DIFFERENCE`、`BUSY`、`SCHEMA_VERSION` | 复演差异、写锁繁忙或模式版本不符 |

## 后续范围

多腔串联与回压、方向性斜入射、分段链形及触底、波向相关锚土承载记忆、跨舱水路、带角速度和扶正力矩的横摇、阵列端部旁路绕射、独立双侧背浪观测与对照资格。
