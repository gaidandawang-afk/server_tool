# vLLM external FT 对照与 SGLang 诊断轮

## 固定范围

用户要求调查空闲 kill 后自行 pause，以及 scale_down 提前/延后送达造成的阶段错位，
本轮只做代码对照和一次已授权诊断，不选定产品修复。

- Ascend PR [fangyuchu/vllm-ascend#110](https://github.com/fangyuchu/vllm-ascend/pull/110)，
  本次读取 HEAD `9a484583766eb0a1b1f88695f44370aaf95b49fb`。
- PR 的 NPU WorkerSentinel 继承 `vllm.v1.worker.sentinel.gpu_worker_sentinel.WorkerSentinel`。
  继续读取其关联上游 [vllm-project/vllm#46370](https://github.com/vllm-project/vllm/pull/46370)，
  HEAD `1ff50b949b9fd695eedc599f23de6a90f9cfc087`，审查讨论也直接链接该 PR。
  **未取得 PR110 实际测试环境所安装 vLLM 的精确提交**；以下上游细节对应这个
  固定源码版本，不能当作 PR110 测试环境的已验证 provenance。
- SGLang 功能基线保持 `c376a18199`；本轮日志派生提交 `42ac4d1688`。
  Mooncake wheel 保持 d727290c 对应版本和原 SHA256。

源码下载在 `work/ft-c376-timing/vllm-pr110/`，上游置于 `upstream/`。
外部代码只作设计分析，未用于执行 SGLang 测试或定义 oracle。

## 空闲 kill：需要区分全组空闲和本 rank 暂无请求

PR110 的 `test_worker_kill_survivor_unhealthy_and_dead_rejects_retry` 在 kill
rank3 worker 后，明确通过 `_driving(*all_ranks)` 持续请求各引擎，再等待存活引擎
UNHEALTHY、受害引擎 DEAD。它测试的是继续进入故障通信后的发现，**没有覆盖
kill 后保持全组空闲、无新请求时存活引擎自行暂停，也没有 scale_down E2E 用例**。

NPU `fault_barrier_wrapper` 包装 execute_model/sample_tokens：首次异常设置
`worker_faulted=True`、reset_device，后续包装调用返回空结果，避免继续触碰损坏
设备流。它是遇到执行异常后的隔离，不是空闲期间对其他进程的后台死亡探测器。
`query_mask` 注释也明确：NPU mask 由恢复流程在 host 侧更新，首次故障可能仍全零
（该实现约定 0=live、1=dead），编排器需根据外部集群信息决定 retry/scale_down。

上游 DPEngineCoreProc 的普通路径在无工作时可阻塞于 `_process_input_queue()`。
全组已停止工作时会跳过 dummy 和后续 DP 状态通信；本 rank 无请求但
`engines_running=True` 时仍执行 dummy batch、参与 DP 通信。因此：

- 单个 rank 无请求，不代表它不参与故障发现；它仍可能通过 dummy/collective 异常暂停。
- 初始全组完全空闲时，未找到保证存活引擎主动感知 peer kill 并统一 UNHEALTHY 的机制。
- 不能说 external 模式不支持异常后自行暂停：`fault_tolerant_wrapper` 会捕获
  busy-loop 异常，调用 `on_fault`，随后等待 `resumed`。
- 不能把“永远空闲不检测”作为所有阶段的结论：所读上游在成功 scale_down 后，
  `coordinator_disabled` 为真，不再因普通全局空闲而停转，继续 dummy stepping。
  此处 coordinator 是 vLLM DP wave coordinator，与 Mooncake coordinator 无关。

源码位置：
[PR110 kill 测试](https://github.com/fangyuchu/vllm-ascend/blob/9a484583766eb0a1b1f88695f44370aaf95b49fb/tests/e2e/pull_request/four_card/fault_tolerance/test_fault_tolerance_e2e.py)、
[NPU 隔离与 mask 查询](https://github.com/fangyuchu/vllm-ascend/blob/9a484583766eb0a1b1f88695f44370aaf95b49fb/vllm_ascend/worker/sentinel/npu_worker_sentinel.py#L37)、
[上游 DP 循环](https://github.com/vllm-project/vllm/blob/1ff50b949b9fd695eedc599f23de6a90f9cfc087/vllm/v1/engine/core.py#L2208)。

## scale_down：它有额外的接收与恢复条件

| 阶段 | 所读 vLLM 源码行为 | 对命令送达时序的意义 |
| --- | --- | --- |
| HTTP 接收 | 返回 202，后台分发恢复 | 编排器能向所有引擎发出命令，无须等第一台完成 |
| EngineCore 接收 | 独立 `process_input_sockets` 线程直接处理 FT utility，不排进 busy-loop 普通输入队列 | busy loop 已在等待恢复时仍能接收命令 |
| 接收门槛 | `EngineCoreSentinel.handle_command` 仅在 `status_type == UNHEALTHY` 时执行 | HEALTHY、DIAGNOSING、DEAD 都拒绝；早到不会直接进入 EPLB |
| 故障阶段 | `on_fault` 清 `resumed`、中止请求，DIAGNOSING 查询后进入 UNHEALTHY | 运行异常与可恢复状态区分，不只根据某个远端进程已死亡 |
| 恢复开始 | 同一 recovery round，在存活集合上重建 EngineCore DP Gloo 组 | 早到者等待其他恢复参与者加入新组，而不是与它们下一轮旧模型通信配对 |
| Worker 恢复 | retry/reset、重建相应 CPU 组、重放累计死亡集合，再确定性重分布/磁盘加载 | 不是让原有组靠下一次 EPLB 通信继续发现待移除成员 |
| 完成 | 新 DP 组 MIN all-reduce 汇总成功，再设置 HEALTHY、`resumed.set()` | 单个引擎本地完成不足以独自恢复服务 |

同一轮所有引擎应使用相同非空 request_id，作为恢复 rendezvous key。NPU 的
scale_down 在父类恢复后还有 dummy batch 与 synchronize 验证。

**这些条件减轻了用户指出的早到/晚到冲突，但不能据此保证任何时序都成功。**
如果编排器在部分引擎尚 HEALTHY/DIAGNOSING 时发送，部分会拒绝，已接受者可能
等不到对端而超时。独立输入线程本身也不能安全打断任意正在运行的模型操作；
它配合 UNHEALTHY 门槛和 busy-loop 等待才构成所读恢复流程。

证据：
[独立输入线程分发](https://github.com/vllm-project/vllm/blob/1ff50b949b9fd695eedc599f23de6a90f9cfc087/vllm/v1/engine/core.py#L1792)、
[命令门槛](https://github.com/vllm-project/vllm/blob/1ff50b949b9fd695eedc599f23de6a90f9cfc087/vllm/v1/fault_tolerance/engine_core_sentinel.py#L113)、
[恢复组与成功汇总](https://github.com/vllm-project/vllm/blob/1ff50b949b9fd695eedc599f23de6a90f9cfc087/vllm/v1/fault_tolerance/engine_core_sentinel.py#L355)、
[Worker scale_down](https://github.com/vllm-project/vllm/blob/1ff50b949b9fd695eedc599f23de6a90f9cfc087/vllm/v1/worker/sentinel/gpu_worker_sentinel.py#L167)。

## 本轮 SGLang 诊断结果

旧 task 项目目录保存 f5ac659dd6，工具拒绝将它隐式复用成新提交；没有覆盖或清理。
改用平坦 profile `ft-c376-phase`，独立任务/源码根与端口 6290–6299。
GPU 1/2/3/5 的共享运行已获本轮明确授权，启动前每卡可用 70710 MiB，
既有 PID 3104303/3104228/3104304/3104298，利用率约 95–100%。

```powershell
python skills/test-service/scripts/run-case.py --profile profiles/ft-c376-phase.local.env --case sglang/fault-kill-pause-double-scale-down --name phase-diag-r1-20260914 --timeout 900 --allow-busy-gpus
```

结果 **PASS 33/33**，包括 DP0/DP3 固定精度 oracle、死亡 rank 拒绝路由、
任务进程组清理和源码干净。源提交 42ac4d1688，是带日志的诊断轮，不能计为
未经修改 c376 的重复验证。未再运行 Graph；之前 Graph PASS 仍是原记录。

| DP0 分段 | 秒 |
| --- | ---: |
| FT dispatch 到 scheduler handler | 25.597 |
| 前置 barrier | 30.021 |
| EPLB/权重恢复 | 45.173 |
| 后置 barrier | 0.001 以下 |
| 收齐 ACK 总计 | 100.798 |

两个存活 rank 都停在 Python MLP 调用序号 72，第一窗口结束后相差约 14 ms
抛出 membership loss，并处理同一个 scale_down。**这次没有复现旧 120 秒失败轮
只有一个 survivor 异常的情况，不能据此证明或排除自暂停导致分叉。**

新日志补齐了此前欠缺的状态证据（UTC）：

1. 06:44:15，DP3 已处于 pre_barrier，`ElasticEPState.active_ranks_cpu=[1,0,0,1]`，
   但 TP/WORLD 的 `GroupCoordinator.active_ranks_cpu=[1,0,1,1]`，device/CPU epoch=3。
2. 06:44:16.313，coordinator 记录 DP2 heartbeat timeout。
3. 后续两端采样均为 `[1,0,0,1]`、epoch=4，但仍停在 pre_barrier，直到
   06:44:44.212 第二窗口到期才返回。**成员状态更新与失败操作完成不是同一个时刻**。
4. EPLB 约 45 秒；阻塞栈落在 `update_weights_from_disk`、模型权重加载路径。
   相比空闲卡诊断轮约 7 秒明显变慢，但本次有共享 GPU 竞争，且缺少磁盘/拷贝分项计时，
   不能把增量全部归因于 GPU 竞争，更不能归因于 coordinator 窗口。

后续方向仍需分开验证：若确认运行阶段分叉，应设计可让所有 survivor 有界进入的
恢复入口；若优化第二窗口，应同时考虑“FT 目标何时交给 PG”和“已失败操作何时释放”。
仅轮询到成员数组匹配不能令已经等待中的 barrier 自动返回；也不能直接删除自暂停后
假定命令会自然对齐。当前未改自暂停、barrier、窗口或成员协议。

## 本地 artifact

- [完整结果](D:/Codex/tools/server_tool/work/ft-c376-phase/artifacts/phase-diag-r1-20260914/output/result.json)
- [完整服务日志](D:/Codex/tools/server_tool/work/ft-c376-phase/artifacts/phase-diag-r1-20260914/output/server.log)
- [运行后资源检查](D:/Codex/tools/server_tool/work/ft-c376-phase/post-run-check.json)
- [PR110 固定版本元数据](D:/Codex/tools/server_tool/work/ft-c376-timing/vllm-pr110/metadata.json)
- [关联上游版本元数据](D:/Codex/tools/server_tool/work/ft-c376-timing/vllm-pr110/upstream-metadata.json)

早期快照和最初 fetch 到旧本地 artifact root 的副本仍保留；新 profile 的最终
artifact root 已独立为 `work/ft-c376-phase/artifacts`，上述链接指向最终副本。
