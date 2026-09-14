# Mooncake coordinator 与 SGLang FT 的完整衔接分析

## 范围、结论强度与前述纠正

SGLang 唯一功能验证基线为 `c376a181992426f915a2a08bfc7509e458df5119`。
Mooncake 为指定分支 `codex/mooncake-nohca-ft` 的
`d727290c86e4c821a6fc4c22848ae5c0f269f4f5`，与本次 wheel provenance 一致。
Mooncake 当前 checkout 属于另一分支，因此分析使用指定提交的源码快照。
本文补充并修正此前 membership review；本轮没有改产品代码、调整窗口或新增 GPU 实验。

当前证据指向两个需要分别解决的问题：

1. **已定位的延迟来源**：PG 失败 collective 的自动协调等待占用 scheduler 的恢复入口；
   后续 collective 的新负面证据还能再开窗口，造成约 54 秒的 EPLB 前等待。
2. **尚未定位完成的正确性问题**：同一基线一次 120 秒运行没有进入 EPLB，
   仅观察到一个 survivor 的 MLP membership-loss 异常。成员协调完成不能证明
   所有 scheduler 已到达同一恢复阶段，现有日志不足以给出另一 rank 的阻塞闭环。

因此，不能把问题归结为“60 秒太短”，也不能由此直接决定删除 mask 更新、
取消 barrier 或改为主动 deactivate。当前源码能证明 coordinator 的等待政策
参与了延迟，**尚无相同 SGLang、相同配置下 coordinator 引入前后的对照实验，
不能据此声称所有可靠性变化均由这次 Mooncake 引入导致**。

历史成功轮 `ed08120112` 与本次 c376 代码不同。启动参数虽不同，旧版在 FT 下
隐式开启 local control，新版通过显式参数开启，实际分支相同；c376 的 MLP
成员丢失后自行 pause 是实质差异。历史 PASS 不能替代 c376 验证。

## 一条故障链上有三套状态，不能共用一个 active_ranks 概念

| 状态 | 所有者与输入 | 它能证明什么 | 它不能证明什么 |
| --- | --- | --- | --- |
| FT 进程状态、目标拓扑、路由与命令 ACK | SGLang watchdog/manager、用户 FT 指令、scheduler 回报 | FT 已观察死亡、停止接纳或请求恢复；ACK 反映相应操作完成 | 所有 PG 已安装目标成员视图 |
| 各 PG 的 GroupView、epoch、内部 activeRanks 及镜像 tensor | Mooncake coordinator、Agent、communicator | 某个组在某个 epoch 的成员状态 | scheduler 位于同一 MLP 轮次、已经 pause 或完成权重搬运 |
| EP active mask、last_active_ranks、EPLB 布局及模型运行状态 | SGLang ElasticEPState、EP kernel、恢复处理 | EP 的参与者选择及已安装布局 | PG 成员协议已经提交 |

必须纠正最初的对象识别：**c376 的 `update_fault_tolerance_active_ranks`
写的是独立分配的 EP tensor，不是传给 PG 的 mirror**。PG tensor 在
`parallel_state.py` 分配；EP tensor 在 `ElasticEPStateManager._build_state`
分配。按本次检索，未发现所讨论的 FT 指令处理把 PG mirror 直接覆盖的实现。
EP 底层超时也会清位；Python fallback 还有 PG→EP 的复制，均不能倒推为 EP→PG。

Mooncake 明确规定 PG tensor 只提供存储，内容由 coordinator 填充；真正的
成员状态另外存储。因而“若直接覆盖 PG mirror，不能代替成员协议”仍成立，
但**把这条规则套到当前 EP 更新上并据此开药方，是分析对象错误**。
删除 EP 更新后，闲置时未执行 EP kernel 的 mask 可能仍含死亡 rank；EPLB
还会读取该状态。保留现有操作是否足够、何时安装它，必须放在完整恢复契约内判断。

## 没有 forward 时，如何发现死亡、如何传到 SGLang

### 本次无 RDMA 环境实际使用的 EP 路径

本次运行的 EP 路径判断为 `Buffer._use_fallback == False`，即调用
`self.runtime.dispatch/combine`，底层为 `MooncakeEpBuffer` 的 CUDA kernel，
通信使用 CUDA IPC/P2P。这里“原生”仅指这版修改后的 C++/CUDA 路径，
不表示使用 RDMA，也不表示未修改的上游实现。

证据链如下：

- SGLang `EPBuffer.get_ep_buffer` 导入的是
  `mooncake.mooncake_ep_buffer.Buffer`，low_latency 模式创建该对象。
- 双 rank 失败轮和两个确认成功轮均有四个进程的
  `[EP] IBGDA unavailable, using P2P-only path` 日志。
  这条初始化日志单独不能证明最终 fallback 值，需要继续检查 connect。
- `Buffer.__init__` 最初按 `ibgda_disabled()` 设置 `_use_fallback`，但
  `connect()` 交换 IPC handles 后，以 `runtime.use_fast_path()` 重新赋值。
  `MooncakeEpBuffer::use_fast_path()` 在无 IBGDA 时检查
  `p2p_transport_->allPeersAccessible()`；为假时必有
  `IBGDA unavailable and P2P not fully accessible. Using fallback ...` 警告。
  已检索本次双 rank 和诊断日志，没有这条警告或 IPC exchange failure。
  因此双 rank 的最终分支由源码控制流和运行日志共同推断，日志未直接打印该 bool。
- Graph rejoin 的 `node3-rejoin.log:34` 则直接打印
  `Prepared deferred local EP fast path: fallback=False`。
- 原始失败轮 `mooncake-transport.env` 为 `mode=mixed-nvlink`、
  `MC_FORCE_TCP=1`、`MC_INTRANODE_NVLINK=1`，
  `MOONCAKE_EP_FORCE_FALLBACK=<unset>`。TransferEngine 的 TCP/NVLink
  组合配置不能等同于 Python EP `_use_fallback` 的选择。

因此，本次 EP forward 的 `ElasticEPState.active_ranks` 传到
`MooncakeEpBuffer::dispatch/combine`，再以 `active_ranks.data_ptr<int32_t>()`
传入 kernel；kernel 超时可以直接执行 `active_ranks[src_rank] = 0`。
Python fallback 中 `active_ranks.copy_(backend_active_ranks)` 是另一条分支，
不能用它解释本次正常 EP forward 的更新来源。没有 forward 时则仍须分析
PG 后台更新、MLP 检查和 FT 显式更新，不能假定 EP kernel 会自行执行。

可复查位置：
[Python 分支选择](D:/Codex/tools/server_tool/work/ft-c376-timing/coordinator-review/mooncake/mooncake-wheel/mooncake/mooncake_ep_buffer.py:325)、
[C++ fast-path 条件](D:/Codex/tools/server_tool/work/ft-c376-timing/coordinator-review/mooncake/mooncake-ep/include/mooncake_ep_buffer.h:143)、
[失败轮 P2P 日志](D:/Codex/tools/server_tool/work/ft-c376-validation/artifacts/double-r1-20260914/output/server.log:219)、
[rejoin 明确分支日志](D:/Codex/tools/server_tool/work/ft-c376-validation/artifacts/graph-rejoin-r1-20260914/output/node3-rejoin.log:34)。

“没有模型 forward”与“没有任何 collective”必须分开。

### Mooncake 独立的后台路径

AgentHost 的后台 tick 每约 1 秒发送心跳；coordinator 的 tick 扫描所有 rank，
以最后心跳超过 30 秒判定超时。`handleTimedOutAgent` 使 session 失效、标记
Offline，并对开启 auto-deactivate 的各组更新成员和 epoch，推送新视图。
这条路径不需要模型 forward，也不要求先触发一次 collective。
心跳超时路径本身并不必然再启动一个完整的 30 秒 reconciliation 窗口。

推送链为：coordinator ViewUpdate → AgentHost 串行执行队列 →
Agent `applyGroupView` → communicator `applyViewUpdate` → 内部成员状态与 PG mirror。
这使 **Mooncake 内部可以先完成变更，SGLang 应用代码随后才读取结果**。
它不是直接回调 SGLang 的 pause/EPLB handler。

边界：该机制依赖 Agent/coordinator 后台线程与连接仍正常。只有 GPU forward
卡住而 Agent 心跳还活着，不能仅凭心跳证明该 rank 的数据面健康。
LinkManager 对已 Connected 的 peer 仅在 `health_check_requested` 时推进健康检查，
不能把它描述为对所有活连接无条件周期探测。它每次循环推进一个 eligible peer，
与 coordinator 的 30 秒窗口归属是两件事。

### SGLang 如何观察

| SGLang 当时状态 | PG 是否能后台变更 | 当前代码的观察/响应路径 |
| --- | --- | --- |
| 没有请求，scheduler 仍轮询 | 可以 | 本用例的 DP MLP sync 即便 local batch 为 None/idle 也能做 all-gather；完成后读取 PG mask，和 EP last_active_ranks 比较，发现丢失则抛异常并 pause |
| 已经处于 engine pause | 可以 | 主循环跳过后续 batch/MLP 路径；不能靠那段检查再次推动恢复。循环顶部仍能处理 FT 指令，前提是线程已回到循环 |
| 卡在 collective 或其结果同步 | 可以 | manager/DPC 能下发命令，但 scheduler 的处理入口可能尚不可达；失败 collective 的 auto-sync 等待直接进入命令延迟 |
| 完全没有 collective 的应用场景 | 可以 | PG mirror 可被后台更新；当前检查不是独立的异步 PG→FT 通知，需应用主动读取或已有 FT 控制路径处理 |

`MLPSyncBatchInfo.all_gather` 在 collective 后读取 TP PG mask、做结果 D2H，
再以 `last_active_ranks & ~tp_active_ranks` 检测损失。scheduler 捕获后本地 pause
并报告 fault。这并不是“coordinator 协调结束后所有 survivor 一起进入 pause”。

另一个需审计的边界是 GPU 可见性：`syncActiveRanksMirror` 在独立 stream 上
发起 `cudaMemcpyAsync`，随后发布 host epoch。仅看这段代码，host 看见新 epoch
不能单独作为任意 GPU consumer stream 已读到新 mirror 的证明。
**这是需要检查完整 stream 依赖的候选风险，不是已证实的竞态或本次失败根因**。

## 两种 30 秒，以及两个死亡 rank 为何可能跨窗口

| 计时 | 起点 | 目的与完成条件 |
| --- | --- | --- |
| Agent heartbeat timeout：30 秒 | 每个 Agent 最后一次有效心跳 | 识别进程/连接失联；tick 遍历所有 rank，不等待一个 rank 完成才检查另一个 |
| Fault reconciliation window：30 秒 | 第一份有效负面 link evidence | 收集更多故障报告，默认值为 10 秒 collective timeout 的三倍；固定 deadline，不因后续报告延长 |

coordinator 使用一个 reconciliation context，可汇集多个 rank、多个 group 的
pending sync。**不是每个死 rank 独占一个窗口，也不是 coordinator 每 30 秒
才探测下一个 rank**。窗口关闭后到达的新负面证据可以再开下一窗口。
已有 heartbeat 判死也不等于所有正在等待的 sync 立即提前返回。

诊断成功轮的完整因果时间线（UTC）：

| 时间 | 事件与含义 |
| --- | --- |
| 02:13:37.062 | DP1 相关负面证据打开首窗口 |
| 02:13:40 | 测试 kill DP2；kill 发生不等于 coordinator 此时已收到该 peer 的有效故障证据 |
| 02:13:43 | FT apply 下发；scheduler 尚在等待旧 collective 路径结束 |
| 02:14:07.068 | 首窗口关闭，两个 survivor 报 MLP membership loss，随后处理排队的 FT 指令 |
| 02:14:07.075–.092 | EPLB 前 barrier 仍尝试 DP2，产生新的负面证据，打开第二窗口 |
| 02:14:09.848 | DP2 心跳超时；第二窗口未因此提前结束 |
| 02:14:37.098 | 第二窗口到期；开始 EPLB |
| 02:14:44 | 权重恢复完成，收齐 ACK |

能证明的是：该次 barrier 仍对 DP2 发起操作并再次进入协调。
为什么第一窗口没有让这个后续操作避免尝试 DP2，不能只凭日志归结为
“全局完全没发现 DP2”；还需要该操作提交时的 group、epoch、成员快照及负面证据
被接收/应用的对应关系。未补齐之前，不把具体组间传播或 task snapshot 原因写死。

精确分解为 apply→handler 23.507 秒、pre-barrier 30.024 秒、EPLB/权重加载
7.312 秒、post-barrier 0.003 秒，总 ACK 60.850 秒。
因此之前的“54 秒缩容”实际上是约 54 秒 **EPLB 之前的等待**，不是数据搬运时间。

另一次 c376 成功运行在较晚的首个 collective 超时后开窗口，窗口结束时两个
Agent 均已 heartbeat timeout，只观察到一个窗口，apply→完成约 42 秒。
另一 c376 成功轮复现两个窗口、约 61 秒。这排除了“两个 rank 必然两个窗口”。

## Coordinator 能对齐什么，barrier 仍承担什么

auto-sync 保证发生故障的 collective 经过 authoritative view 协调后再完成；
GroupView ACK 表示对应成员视图应用。两者均不携带 SGLang 的 MLP 轮次、pause
入口、EPLB 开始/结束、权重可用和 Graph replay 准备状态。
相同成员视图不意味着应用进度相近，也不自动消除一个 survivor 先 pause、
另一个仍在下一 collective 内等待的可能性。

本轮保留 EPLB 前后 barrier。前者用于进入重分布前的相遇，后者用于重分布后
继续运行前的同步；它们当前也可能承担额外的故障发现，因而承受 coordinator
窗口延迟。应先解决“进 barrier 前成员与应用恢复阶段是否已明确”，再评估成本。
删除 barrier 需要独立证明替代机制能约束所有 survivor 的阶段偏差并保障权重完成，
不能只用 PG epoch 相同或一次成功作为依据。

120 秒失败反例必须保留：第一窗口结束后仅 DP3 留下 MLP membership-loss 异常，
DP0 无相应日志，直到 manager timeout 都没有 EPLB start。缺少 DP0 的准确栈、
task 序号、组视图与 pause 入口日志，故不能证明死锁闭环，也不能宣布调大预算已修复。
同一基线 120/180 秒结果为两次 PASS、一次 FAIL；Graph kill→缩容→rejoin 已有
78/78 PASS，不能用来覆盖这个双 rank 反例。

## 集成方案应先确定契约，再选 API

建议把恢复视为一次有明确阶段的操作；以下是需要满足的条件，不是已经实现的修复：

1. FT 确定目标成员并停止接纳后，所有 survivor 必须能有界地退出旧工作并报告
   到达恢复入口。需先补齐 c376 本地 self-pause 与 PG 自动完成之间的时序证据。
2. 对 MLP、EPLB 等实际使用的各组，确认目标成员视图及其可见性；不能只更新 EP
   mask，也不能用一个组的 epoch 代表所有组。FT 已知死亡是否提交给 Mooncake，
   应根据这一阶段的延迟与 ACK 行为选择，不能先假定主动 deactivate 一定更快。
3. 在明确旧操作处理方式和目标 PG 成员后，安装 EP/EPLB 状态并执行已有阶段同步。
   manager 的完成 ACK 应对应权重、成员、survivor 运行状态满足契约。
4. rejoin 另需确认新 incarnation/rank epoch、各组接纳、EP 布局和 CUDA Graph
   重建/重放准备完成，才恢复路由；不能把旧进程的 mask 位重新置一当作完整加入。

两种候选路径的取舍：

| 路径 | 潜在收益 | 必须解决的条件 |
| --- | --- | --- |
| 继续让 Mooncake 自动识别，FT 消费明确的成员完成结果 | 保留自动故障处理，减少双重成员决策 | 无 collective 和阻塞 collective 时均有有界恢复入口；明确视图更新通知/读取及所有 survivor 的阶段一致性 |
| FT 将已知移除集合通过正式成员协议提交给 Mooncake | 避免已知死亡仍只等待数据面重新发现；可能批量表达目标 | deactivate 的 old/new online ACK 集合仍可能含刚被 kill、尚未 Offline 的 rank；需验证提交、在途 task 和所有组映射，不能保证立即完成 |

当前代码没有 coordinator 关闭旁路：初始化在 global rank 0 启动 coordinator，
各 context 连接它，communicator 依赖 AgentHost。若要保留这版 PG 而去掉 coordinator，
属于改变其成员控制实现，不能通过一个运行参数完成。

可以设置 reconciliation window 为零或更短，但只去掉固定收集等待，不能替代
heartbeat、成员 ACK、失败操作处理或应用阶段同步。auto-sync/auto-deactivate
可通过相应 options 构造器调整，但 SGLang 当前显式 tensor options 使相关环境变量
不能直接覆盖默认值。关闭 auto-sync 意味着 FT 必须接手未协调失败操作的完整处理。
这些均不是当前已验证修复。

## 下一步定位的最小证据，而非继续堆长实验

优先定位 120 秒反例，并覆盖后续 DP2 再次被 barrier 使用的原因。同一次日志应记录：

- 每个 survivor 的 scheduler 轮次、pause 进入/退出、FT 指令排队/开始/ACK。
- 每个 collective 的 group、op、task 序号、提交和完成时间、所用成员与 epoch。
- 负面证据的 reporter/peer/session、窗口打开/关闭、每组视图应用与 mirror 可见边界。
- 超时前抓取当前任务进程栈，确定未报异常的 survivor 停在哪个等待。

先用这些记录区分“旧操作仍等协调”“新旧 MLP 轮次分叉”“不同组或快照未跟上”
和“GPU mirror 观察时序”，再选择局部修复。窗口实验应在恢复入口正确性明确后，
固定同一代码与启动配置，一次只改一个变量。成功标准仍包括双 rank 完整精度、
CUDA Graph kill→缩容→rejoin，以及各 survivor 有界到达和完成恢复阶段。

## 可复查证据

### 本轮已准备的诊断补丁及运行边界

后续更新：用户已授权共享 GPU 诊断，42ac4d1688 在独立 profile ft-c376-phase
完成 33/33 PASS。新成员采样证据、100.798 秒分解及 vLLM external 对照见
[后续调查](D:/Codex/tools/server_tool/skills/test-service/cases/sglang/REVIEW-2026-09-14-VLLM-EXTERNAL-FT.md)。
以下“未运行/待授权”保留为准备阶段记录，不代表当前状态。

在原隔离 worktree `work/ft-c376-timing/source` 和分支
`codex/debug/ft-c376-double-timing` 上提交 `42ac4d1688`。
它在原 instrumentation-only 提交 `f5ac659dd6` 上增加日志，功能基线仍为 c376。
该新提交尚未进行 GPU 运行，不能计为 c376 功能验证或修复成功。

新增 `ft_diagnostics.py` 每 5 秒记录 scheduler 当前阶段、MLP 调用序号、
是否 pause、FT request ID/目标，以及 TP/WORLD 的 `active_ranks_cpu` 和
device/CPU `get_current_epoch()`。同一阶段超过 10 秒时记录 scheduler 线程的
Python 栈。阶段标记区分 collective 调用、结果 D2H、成员检查、异常处理、
FT handler、pre-barrier、EPLB 和 post-barrier。

观察线程不读取/复制 CUDA tensor，不下发 collective 或成员变更。
CPU 数组与 epoch 是分次采样，不是原子视图；MLP 序号是每进程 Python 调用序号，
不是 Mooncake 内部 task ID。该补丁优先用于确定 120 秒反例的应用阻塞位置，
不能单凭它证明底层 task 成员快照或 GPU mirror stream 的完整时序。
周期日志与阶段标记仍可能影响线程调度，需保留无 instrumentation 的 c376 验证。

本地检查通过：四个文件 AST 解析、诊断模块 CPU-only 模拟采样/阻塞栈/单次启动，
以及移除新增诊断调用和 import 后三个修改文件的 AST 与 f5ac659dd6 完全相同。
任务内检查脚本为 `work/ft-c376-timing/check_ft_diagnostics.py`；Git whitespace 检查通过。

新检查发现 GPU 1/2/3/5 已有计算进程，分别为 PID
3104303/3104228/3104304/3104298，每卡进程使用 27138 MiB，
每卡可用 70710 MiB，GPU 利用率均为 100%。这些是检查当时的快照，不是持续保证。
未操作这些进程，未启动新实验。按 server_tool 的共享 GPU 规则，
本次共享运行需要明确授权；授权后仍须重新检查 GPU、端口、目录和进程。

准备执行的原失败契约（单次、有界，不改变 pass criteria）：

```powershell
python skills/test-service/scripts/run-case.py --profile profiles/ft-c376-timing.local.env --case sglang/fault-kill-pause-double-scale-down --name phase-diag-r1-20260914 --timeout 900 --allow-busy-gpus
```

修复分支选择依赖证据：如果是一端已 pause、另一端仍等待下一轮 MLP，优先修正
本地自行 pause 与共同退出旧调度阶段的衔接；如果存活调度器均到达恢复入口，
但目标死亡集合尚未应用到相关 PG，则评估 FT 批量成员提案及其 ACK 条件。
两种路径均保留当前 EPLB barriers；调小窗口不能替代上述正确性条件。

运行命令、结果、原始 artifact 链接与时间明细见
[计时报告](D:/Codex/tools/server_tool/skills/test-service/cases/sglang/DEBUG-2026-09-14-C376-DOUBLE-TIMING.md)。
源码快照均从上述固定提交导出，保留原始行号：

- [PG mirror 与 auto-sync 契约](D:/Codex/tools/server_tool/work/ft-c376-timing/coordinator-review/mooncake/mooncake-pg/torch/include/mooncake_backend.h:36)
- [Agent 后台心跳](D:/Codex/tools/server_tool/work/ft-c376-timing/coordinator-review/mooncake/mooncake-pg/src/control_plane/agent_host.cpp:573)
- [coordinator 全 rank 超时扫描](D:/Codex/tools/server_tool/work/ft-c376-timing/coordinator-review/mooncake/mooncake-pg/src/control_plane/coordinator.cpp:554)
- [Agent 应用视图](D:/Codex/tools/server_tool/work/ft-c376-timing/coordinator-review/mooncake/mooncake-pg/src/control_plane/agent.cpp:158)
- [communicator 镜像复制](D:/Codex/tools/server_tool/work/ft-c376-timing/coordinator-review/mooncake/mooncake-pg/src/mooncake_communicator.cpp:1346)
- [communicator 视图应用](D:/Codex/tools/server_tool/work/ft-c376-timing/coordinator-review/mooncake/mooncake-pg/src/mooncake_communicator.cpp:1486)
- [LinkManager 探测与健康检查](D:/Codex/tools/server_tool/work/ft-c376-timing/coordinator-review/mooncake/mooncake-pg/src/control_plane/link_manager.cpp)
- [MLP 同步后读取 PG mask 并检测丢失](D:/Codex/tools/server_tool/work/ft-c376-timing/coordinator-review/sglang/python/sglang/srt/managers/scheduler_components/dp_attn.py:190)
- [idle batch 仍准备 MLP sync](D:/Codex/tools/server_tool/work/ft-c376-timing/coordinator-review/sglang/python/sglang/srt/managers/scheduler_components/dp_attn.py:373)
- [scheduler 本地异常与 pause](D:/Codex/tools/server_tool/work/ft-c376-timing/coordinator-review/sglang/python/sglang/srt/managers/scheduler.py:1906)
- [scheduler 指令处理与 pause 分支](D:/Codex/tools/server_tool/work/ft-c376-timing/coordinator-review/sglang/python/sglang/srt/managers/scheduler.py:2030)
- [独立 EP 状态与 EPLB barriers](D:/Codex/tools/server_tool/work/ft-c376-timing/coordinator-review/sglang/python/sglang/srt/elastic_ep/elastic_ep.py)
