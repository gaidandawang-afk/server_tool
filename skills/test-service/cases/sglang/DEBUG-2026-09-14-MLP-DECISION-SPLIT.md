# 已复现：MLP 第 21/22 次调用分叉

## 范围与结果

用户要求用 SGLang 日志判断是否实际存在跨轮暂停，不测试或修改 Mooncake 原生逻辑。
本轮沿用 Mooncake d727290c 对应 wheel，SGLang 唯一功能基线仍是 c376a18199。
日志派生提交为 `2de908f3979dabbfeede3a315c91aa356ac931bf`，位于隔离 worktree
`work/ft-c376-timing/source`、分支 `codex/debug/ft-c376-double-timing`。

执行原双 rank 用例，**FAIL 21/23**：scale_down 未完成，未到精度阶段。
manager 控制预算 120 秒、用例观察预算 180 秒；任务进程组清理、源码干净检查通过。
本次日志直接记录到 DP0 在第 21 次 MLP 判断故障并离开 MLP，DP3 已在第 21 次
判断无故障并进入第 22 次，随后两端长期停在不同操作中。

## 日志如何取得

新增 `ft_diagnostics.mlp_decision(lost, group)` 包装原有 `if` 条件。
原表达式只求值一次，函数原样返回该 bool；没有改变异常条件、pause、barrier
或 collective 顺序。每 rank 保留最近 64 次 `(seq, time, group, lost, epoch)`，
在故障或阻塞时输出。没有额外读取 GPU tensor；epoch 是判断之后的 host 读取，
并非和 GPU 判断同时取得的原子快照。

本地检查通过：AST、原始判断值返回、有限历史记录、已有 observer 检查，
剥离新增诊断包装/调用后 AST 与前一诊断基准一致，`git diff --check` 通过。
诊断仍可能影响调度概率；本轮证明该路径可发生，不用于估计原基线故障率。

## 直接记录到的分叉

以下时间为同一主机 monotonic 秒；MLP 序号为本地 Python 调用序号，非 Mooncake
内部 task ID。两端记录均从第 1 次开始、group_name=`3`，故障前 1–20 次均 False。

| rank | MLP 序号 | 判断完成时刻 | 原有条件的结果 | 随后读取的 epoch |
| --- | ---: | ---: | --- | ---: |
| DP3 | 20 | 4400670.277682408 | False | 2 |
| DP0 | 20 | 4400670.279296450 | False | 2 |
| DP3 | 21 | 4400670.290677888 | False | 2 |
| DP0 | 21 | 4400700.427299852 | True | 3 |

DP3 的第 21 次判断比 DP0 早 **30.136622 秒**。DP3 随后进入第 22 次，
直到被任务清理都没有该次判断返回的记录。

UTC 时间线：

- 07:23:23.242：首个 negative LinkEventReport 打开 coordinator 窗口。
- 07:23:28：manager 已向 DP0/DP3 分发同一 scale_down，DPC 当即收到。
- 07:23:34–35 的阻塞记录：DP3 已处于 MLP 22、DP0 处于 MLP 21；
  两端都停在 `tp_info[tp_active_ranks[...] == 0] = fallback_tensor`。
- 07:23:53.244：窗口结束；DP0 第 21 次判断 True，抛异常，进入 pause，
  随后收到排队的 scale_down。两次 sync_after_failure 返回 NoPending，
  DP0 进入 pre_barrier。
- 07:23:55.311：DP2 heartbeat timeout。
- 07:24:59–07:25:00：两端 TP/WORLD CPU 成员数组均为 `[1,0,0,1]`，
  device/CPU epoch 均为 4；DP0 仍在 pre_barrier，DP3 仍在 MLP 22。
- 07:25:28：manager 的 120 秒恢复预算耗尽。
- 07:26:28：观察结束，状态为 `0=unhealthy,1=dead,2=dead,3=healthy`；
  用例记录缩容失败。07:26:29 结束，清理和源码检查通过。

两端 Python 栈分别落在：

- DP0：`handle_fault_tolerance_command` → `maybe_rebalance_after_rank_fault`
  → `group.barrier()` → `torch.distributed.barrier(group=self.cpu_group)`。
- DP3：MLP 22 的 `MLPSyncBatchInfo.all_gather` →
  `tp_info[tp_active_ranks[:num_ranks_in_tp_info] == 0] = fallback_tensor`。

这确定了应用层执行阶段分叉和持续阻塞。Python 栈不显示 C++ task 的全部内部
等待依赖，不能将未记录的每条底层依赖也描述为已证明。

## 对之前假设的修正

“一次 MLP 完成后，所有存活 rank 都知道有故障”不是当前 SGLang 实现已保证的条件。
在本轮，DP3 第 21 次 MLP 已检查通过并推进，而 DP0 同次调用稍后才经故障协调返回。
检查动作不是所有 rank 同时执行，使用的成员状态也没有绑定为该次 MLP 的共同快照。

固定 Mooncake 源码中，worker 在本地 `task_detected_failure[i]` 为真时才调用
`syncAfterFailure()`，再标记本地 task DONE；已完成本地操作不会因后续协调自动
回滚 SGLang 已作出的 False 判断。这解释了为何不能从 all-gather 的名字推导出
“所有应用检查在同一故障视图下同时完成”。

本轮 False 时记录到的 host epoch 也是 2；因此尚无证据将此次分叉归因于
“host epoch 已经更新，但 GPU tensor 可见性落后”。应优先处理已观察到的
检查时刻与恢复阶段错位，而不是先改 Mooncake。

下一步 SGLang 候选方向：本地发现故障先形成持续的暂停意向，将它作为后续 MLP
共享元数据参与汇总；由共同结果决定退出 MLP，而不是本地读到故障立即离开。
配合所有存活 rank 已到 UNHEALTHY 的 scale_down 门槛，避免命令提前切入 EPLB。
这只是待审查方案；还需检查故障跨轮、连续故障、命令早到和已有 forward 异常路径，
本轮没有实现或验证修复，也没有修改 Mooncake。

## 复现与 artifact

平坦 profile `ft-c376-split`，远端根 `/data2/iws/tasks/ft-c376-split`、
`/data2/iws/projects/ft-c376-split`，端口 6260–6269。
本轮延续用户授权的共享诊断：GPU 1/2/3/5，既有计算进程保留。
新 profile 首次配置的端口范围超过工具允许范围，被本地校验拒绝；改为上述范围后
才创建远端任务。没有因此执行额外 GPU 用例。

```powershell
python skills/test-service/scripts/run-case.py --profile profiles/ft-c376-split.local.env --case sglang/fault-kill-pause-double-scale-down --name mlp-decisions-r1-20260914 --timeout 900 --allow-busy-gpus
```

- [结果](D:/Codex/tools/server_tool/work/ft-c376-split/artifacts/mlp-decisions-r1-20260914/output/result.json)
- [完整日志](D:/Codex/tools/server_tool/work/ft-c376-split/artifacts/mlp-decisions-r1-20260914/output/server.log)
- [逐 rank 判断记录](D:/Codex/tools/server_tool/work/ft-c376-split/artifacts/mlp-decisions-r1-20260914/decision-analysis.json)
- [启动前资源检查](D:/Codex/tools/server_tool/work/ft-c376-split/pre-run-check.json)
- [运行后资源检查](D:/Codex/tools/server_tool/work/ft-c376-split/post-run-check.json)

该轮已提供所需分叉证据，未继续堆重复实验。原 120 秒失败只有另一 survivor 的
异常日志，本轮补齐了一种同类失败路径，不能声称已追溯证明历史每次失败均同因。
