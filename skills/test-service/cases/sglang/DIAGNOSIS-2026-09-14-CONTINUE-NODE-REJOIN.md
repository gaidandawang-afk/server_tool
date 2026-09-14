# continue 整节点退出/rejoin：请求取消广播阻塞

## 结论与边界

基线 c376a181992426f915a2a08bfc7509e458df5119 的两轮全量验证都在 degraded_dp0 超时，未执行重启节点/rejoin。补充三轮逐步增加观测的诊断，定位到主节点 DataParallelController 在给已退出的 worker 3 广播 AbortReq 时阻塞。不能据此认定 Mooncake rejoin 失败，因为执行尚未到达该阶段。

continue 用例没有下发 FT apply、pause 或 scale_down。故障后的 EP/EPLB 恢复走原有自动路径；本次挂住的位置是 SGLang 请求分发线程。FT 状态观察仍在运行，不能把“未执行 FT 恢复命令”扩大解释成整个服务完全不含 FT 代码。

## 版本与运行

Mooncake 保持 d727290c86e4c821a6fc4c22848ae5c0f269f4f5，wheel SHA256 2bba26627ee25372d07d6f15bd0f2407df0a6c447ad55bfbb55a828dbf9ac21e；未修改或单独测试 Mooncake。

| run | SGLang 源码 | 目的 | 结果 |
| --- | --- | --- | --- |
| full08-continue-rejoin-r1-20260914 / r2 | c376a18199 | 原始功能验证 | 均 FAIL 26/28 |
| continue-node-diag-r1-20260914 | 2de908f3979dabbfeede3a315c91aa356ac931bf | MLP 阶段、成员状态、Python 栈观测 | FAIL 26/28，恢复后存活 rank 持续推进 MLP |
| response-trace-r1-20260914 | 772bb5cbf348deca169dc0ac4186a4a8e3d1833b | 增加按 rid 的进出消息日志 | FAIL 26/28，新请求未被 DPC 接收 |
| abort-stack-r1-20260914 | 75f97d6a81e400b1593aae450836f55e50ac1604 | 增加 AbortReq 各目标发送前后及阻塞栈日志 | FAIL 26/28，直接确认 worker 3 发送阻塞 |

后三轮是基于 c376 的观测分支，不能计作未修改基线的新增概率样本。未实施产品修复。诊断分支 codex/debug/ft-c376-continue-response 位于 work/ft-c376-continue/source。

运行入口为 python skills/test-service/scripts/run-case.py，case 为 sglang/fault-kill-continue-whole-node-rejoin，各轮使用对应 ft-c376-split、ft-c376-continue、ft-c376-continue-stack profile，独立 run 名称、--timeout 1200 --allow-busy-gpus。具体 provenance 和结果保存在各 artifact。最后一轮远端 14:50:57–14:56:44 UTC，结果取回时 SSH 曾断开；重新查询确认 state=failed、exit_code=1，并重新取回完整证据，非根据 SSH 错误判定测试失败。

## 最后一轮直接证据（2026-09-14 UTC）

证据根目录：work/ft-c376-continue-stack/final-evidence/output。

| 时间 | 事件 |
| --- | --- |
| 14:52:37 | 整节点 3 退出；发出故障触发请求 rid=b2b424fceb064382a7be5c53ca0abdd9 |
| 14:53:09 | 触发请求的 30 秒客户端等待结束后产生 AbortReq；DPC 对 target=0/1/2 均记录 begin/done，对 target=3 只有 begin |
| 14:53:14 | 5 秒观测器采得 target=3 阻塞栈：event_loop → dispatcher fallback → send_control_message → sock_send → socket.send_pyobj → socket.send |
| 14:53:15 | DP0 开始故障 EPLB |
| 14:53:34 | Tokenizer 发出 degraded 请求 rid=2e131032d82b4d27810aae92ee003dc1；DPC 没有该 rid 的接收日志 |
| 14:53:45 | DP0 EPLB 完成，耗时 30.035 秒 |
| 14:55:09–14:56:34 | DP0 MLP 序号由 5863 增至 13802；paused=False，active_ranks_cpu 与 ep_active_ranks_cpu 均为 [1,1,1,0]，epoch=3 |
| 14:56:44 | 用例结束；degraded_dp0 curl_rc=28 HTTP=000；各存活节点进程组清理断言通过 |

node0.log:326–365 保存各目标发送结果和直接阻塞栈；:510 保存新请求发送；:619 保存 EPLB 完成；:774–791 保存后续 MLP 持续推进。前一轮 MLP 诊断也观测到三个存活 rank 完成 EPLB 后 barrier 并持续推进，不符合“恢复后集合通信一直卡死”的解释。

## 代码因果链

基线 python/sglang/srt/managers/data_parallel_controller.py:278 的 send_control_message 遍历 self._active_workers，调用阻塞 sock_send(worker, obj)。io_struct.py:2512 的 sock_send 默认 flags=0。本轮实际使用 pickle/send_pyobj 路径，未设置非阻塞标志。

AbortReq 从 event_loop 的 dispatcher fallback 进入该广播。广播发生时 worker 3 仍在目标列表中；整节点退出使目标接收端消失，发送停在该 socket。请求接收和 update_active_ranks 也由同一事件循环处理，因此后续成员更新不能靠这个已被阻塞的线程自行消除阻塞。这里的直接运行证据是 target=3 的栈，不是仅由“缺少日志”推测。

测试 sg_issue_generate_fault_trigger 的 30 秒客户端超时触发了取消，而 native 恢复尚未结束。这解释了触发条件，不表示把测试等待时间调大就修好了服务：真实客户端同样可以提前断开。

## 修复方向与未验证部分

修复应限定在 SGLang 取消广播的发送语义：死亡或断开的目标不能无限阻塞 DPC 主循环。可评估 AbortReq 使用非阻塞发送并单独处理不可达目标；需要明确存活目标暂时不可写时的取消重试语义，不能把所有控制消息一概改成丢弃。

不需要由此改动 Mooncake 原生协议，也没有证据要求给 continue 引入 FT pause/scale_down。修复后仍需完整验证 kill → 降级推理 → rejoin → 全 rank 精度，并覆盖恢复期间客户端取消。本次只完成阻塞根因定位，尚未证明 rejoin 全链路可通过。
