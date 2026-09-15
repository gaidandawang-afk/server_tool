# 删除故障 EPLB 前后同步的验证

## 后续：同配置追加 5 轮

用户要求再测 5 轮。保持 577ad32283bf0733a5b0be8700c3cd3ed49b8bd9、5 秒窗口、Qwen 过滤及已删除的同步逻辑不变，使用同一 ft-c376-no-sync-window5 profile 串行冷启动。每轮独立 preflight、run、artifact，确认清理后启动下一轮；未修改参数或 oracle。

| run | 结果 | 故障首请求 e2e |
| --- | --- | --- |
| window5-r3-20260915 | PASS 51/51 | 47.656 秒 |
| window5-r4-20260915 | PASS 51/51 | 47.953 秒 |
| window5-r5-20260915 | PASS 51/51 | 48.389 秒 |
| window5-r6-20260915 | PASS 51/51 | 47.412 秒 |
| window5-r7-20260915 | PASS 51/51 | 48.252 秒 |

新增 5/5 完整通过，包含降级推理、native rejoin、四 DP 精度与清理。各轮 result.json 提交及 node0.log 的 5000000 us 设置均已核对。没有复现 EPLB 前超时或 DP2 二次故障；连同上次两轮，该配置累计 7/7 通过，观察到的失败为 0/7，不能解释为真实失败概率为零。此前 30 秒窗口的 EPLB 前失败原因仍未查明，不计入不同配置的 5 秒窗口统计。

本批 UTC 04:32:25–04:53:59，完整 artifact 延续 work/ft-c376-no-sync-window5/artifacts/<run>/output，汇总 work/ft-c376-no-sync-window5/repeat5-results.json。未修改功能分支或 Mooncake 源码。

## 后续：过滤保留，协调窗口缩短为 5 秒，两轮冷启动

按用户要求，在 8840164677 上仅 cherry-pick 窗口设置得到 577ad32283bf0733a5b0be8700c3cd3ed49b8bd9。初始化 WORLD PG 前调用 Mooncake 原有 set_fault_reconciliation_window_us(5_000_000)，仍删除 maybe_rebalance_after_rank_fault 中新增的两处 barrier 和 sync_after_failure，保留 Qwen 权重过滤。未修改 Mooncake 原生代码。

| run | 完整结果 | 故障首请求 e2e | DP0 EPLB | DP2 EPLB |
| --- | --- | --- | --- | --- |
| window5-r1-20260915 | PASS 51/51 | 47.426 秒 | 29.570 秒 | 33.831 秒 |
| window5-r2-20260915 | PASS 51/51 | 48.753 秒 | 29.845 秒 | 34.046 秒 |

两轮均完成 kill、存活 DP 推理、整节点 rejoin、四 DP 精度和清理，没有出现 DP2 二次故障或 EPLB 前的 180 秒超时。窗口实际耗时：首轮 UTC 03:29:12.072103 → 03:29:17.080930，第二轮 03:38:40.332577 → 03:38:45.340943，均约 5.009 秒。窗口结束至进入 EPLB 仍约 10 秒；EPLB 权重通信约 30 秒，过滤后的 DP2 重载额外约 4.2 秒。相对此前同样删除同步、过滤但窗口 30 秒的成功轮 73.660 秒，首请求减少约 25–26 秒。

结论仅限本次配置：5 秒原生协调窗口加 Qwen 过滤时，不依赖新增的 SGLang 同步也能连续两轮完成此用例。此前 30 秒窗口版本在 EPLB 前超时的根因仍未定位，本次未重现不能证明其已修复，亦不能将一次失败与两次成功归纳为真实概率或所有故障都只需固定等待。

profile 为 ft-c376-no-sync-window5，远端 task/project 同名，端口 6150–6159，artifact 位于 work/ft-c376-no-sync-window5/artifacts/<run>/output。运行命令、测试契约和其他参数与下文相同。两轮各自 preflight 并保留既有 GPU 进程；源码依然仅在独立实验分支，未合入功能分支。

## 后续：仅增加 Qwen 缺失专家过滤

用户随后要求在删除同步的版本上增加之前验证的 Qwen generate_weight_name_filter。将 8a26a82fb5 单独 cherry-pick 得到 88401646779223e9d183cbab6212a5b795833173；相对 c376 仅两个文件变化：删除同步 10 行、过滤函数增加 19 行。协调窗口仍是 30 秒，没有其他优化或 instrumentation。

| run | 结果 | 说明 |
| --- | --- | --- |
| filter-continue-r1-20260915 | FAIL 23/25 | 故障首请求 180 秒超时，三个存活节点均无 rebalance start；尚未检验到过滤路径 |
| filter-continue-r2-20260915 | PASS 51/51 | 原配置冷启动复跑，降级推理、整节点 rejoin、四个 DP 精度均通过 |

成功轮 UTC 03:18:40 进入 EPLB，DP0/1 在 03:19:09 完成（29.675 秒），DP2 在 03:19:13 完成（33.876 秒），重载造成的差距缩至约 4.2 秒。这轮未重现此前 DP2 路由失效，说明过滤后删除同步的组合可以完成该场景；不能据一轮成功认定同步可普遍删除。首轮的 EPLB 前超时原因尚未定位，不能归因于过滤无效，也不与此前重载后失败混算。

运行 profile 为 ft-c376-no-sync-filter，独立任务/项目目录同名，端口 6160–6169，artifact 位于 work/ft-c376-no-sync-filter/artifacts/<run>/output。实际源码仍位于 work/ft-c376-no-sync/source 的隔离分支。首次尝试复用旧 profile 被工具因远端固定提交不匹配而拒绝，未启动服务；随后使用新 profile 完成上述两轮。两轮清理断言均通过，未修改功能分支。

## 范围

按用户要求，从 c376a181992426f915a2a08bfc7509e458df5119 创建独立分支 codex/debug/ft-c376-no-rebalance-sync，提交 f113912d893a3cf3a06a4afd03f839c652c72557。唯一变化是在 maybe_rebalance_after_rank_fault 中删除新增的 pg.sync_after_failure(device/cpu)、前置和后置 group.barrier，共 10 行。其他函数、mask 更新、force 语义保持不变。

未带入日志补丁、Qwen 权重过滤或短协调窗口。Mooncake 仍为 d727290c86e4c821a6fc4c22848ae5c0f269f4f5、原始 30 秒协调窗口，wheel SHA256 2bba26627ee25372d07d6f15bd0f2407df0a6c447ad55bfbb55a828dbf9ac21e。未修改 Mooncake。原生用例保留已修正的 180 秒故障请求等待并要求 HTTP 200。

## 结果

| run | 场景 | 结果 | 首个失败 |
| --- | --- | --- | --- |
| continue-r1-20260915 | 原生 continue 整节点退出/rejoin | FAIL 30/32 | degraded_dp2：HTTP 503，routed_dp_rank=2 is not active |
| double-r1-20260915 | FT 静态连续 kill DP1/2 后一次 scale_down | PASS 33/33 | 无；DP0/3 精度通过 |
| continue-r2-20260915 | 原生失败用例相同配置冷启动复跑 | FAIL 30/32 | degraded_dp2：HTTP 503，routed_dp_rank=2 is not active |

原生两轮故障触发请求均返回，后续 DP0/1 推理通过；DP2 路由不可用，尚未执行 node3 rejoin。这不是先前客户端 30 秒取消引起的 DPC AbortReq 广播阻塞。全部运行的所属进程清理断言通过。

FT 一轮通过只说明该双 rank 用例在本轮能运行，不能外推其他 FT 场景或稳定通过概率；其 EPLB 自身耗时约 74.7 秒，不能把删除同步解释成已有加速证据。

## 原生失败时间线（UTC）

首轮：DP0/1 02:40:46 完成 EPLB，DP2 从该时刻开始全量重载，到 02:41:11 才完成；DP0 已在 02:40:56 重推 prefill。02:41:21 再次触发故障 EPLB，Tokenizer 记录 FT observed scheduler exception on rank 2。最终 DP2 显式路由返回 503。

复跑：DP0/1 02:55:10 完成 EPLB，DP2 02:55:35 才完成；DP0 已在 02:55:20 重推。02:55:45 再次触发故障 EPLB并上报 rank 2 异常，最终在同一断言失败。

两轮均显示没有后置 barrier 时，其他 rank 会在 DP2 重载结束前进入 forward，随后出现额外故障重平衡。这支持排查提前 forward 与恢复进度差的关系，但本次同时删除三处逻辑，不能独立证明是哪一处删除导致，也没有从空异常文本推断具体 EP 超时类型。测试清理后出现的连接断开和 syncAfterFailure 致命栈不作为原始失败证据。

## 重现与 artifact

profile 为 profiles/ft-c376-no-sync.local.env，源码 work/ft-c376-no-sync/source；远端任务 /data2/iws/tasks/ft-c376-no-sync，源码 /data2/iws/projects/ft-c376-no-sync，端口 6170–6179。GPU 1/2/3/5，每轮 preflight；既有 PID 3104303/3104228/3104304/3104298 各占 27138 MiB，保持不动。模型 Qwen3-30B-A3B-FP8，TP/DP/EP=4，128 冗余专家，mem=0.55，固定 seed，无 overlap/Graph。FT 控制/观察预算 120/180 秒。

```powershell
python skills/test-service/scripts/run-case.py --profile profiles/ft-c376-no-sync.local.env --case sglang/<case> --name <run> --timeout 1200 --allow-busy-gpus
```

case 分别为 fault-kill-continue-whole-node-rejoin、fault-kill-pause-double-scale-down。完整提交、命令、依赖和结果在 work/ft-c376-no-sync/artifacts/<run>/output/result.json，服务日志、请求响应、精度和清理断言也保存在同目录。测试删除提交已通过语法及 diff --check，未合入 codex/dev/ft-nohca。
