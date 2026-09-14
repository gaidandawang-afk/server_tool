# Qwen 缺失专家过滤与 5 秒协调窗口

## 改动和比较范围

针对 continue 整节点退出/rejoin 的恢复耗时，按顺序验证未过滤、过滤、过滤加短窗口。所有源码基于唯一功能基线 c376a181992426f915a2a08bfc7509e458df5119，保留相同的 2de908f397 观测补丁；这些不是未经修改的 c376 性能样本。

- 8a26a82fb5c2e0f751122b4f5e36775b10fc8e86：参照本地 NPU 分支 Qwen3MoeForCausalLM.generate_weight_name_filter，增加 19 行函数，按逻辑层号与专家号筛选 checkpoint 名称，包括权重及量化 scale；不加载其他专家、attention 或 embedding。
- 7c059d3daca5dd32521afa2a093045477154985c：独立诊断提交，在初始化 Mooncake WORLD PG 前调用原有 set_fault_reconciliation_window_us(5_000_000)。只改变实验窗口，不修改 Mooncake，也不将 5 秒推广为产品默认值。
- server_tool 78dae27：修正原用例的故障触发请求，保持连接最多 180 秒并要求 HTTP 200，替换原先 30 秒主动断开且超时也算 issued 的操作。其他 rejoin、状态和精度断言保持不变。客户端取消不是此次性能比较的场景。

Mooncake 仍为 d727290c86e4c821a6fc4c22848ae5c0f269f4f5，wheel SHA256 2bba26627ee25372d07d6f15bd0f2407df0a6c447ad55bfbb55a828dbf9ac21e。模型 Qwen3-30B-A3B-FP8，TP/DP/EP=4、四逻辑节点、128 冗余专家、固定 seed、无 CUDA Graph、无 overlap，使用同一组共享 H20 GPU 1/2/3/5。每轮预检查并保留既有计算进程。

## 已完成比较

| run | 过滤 | 窗口 | 故障首请求 e2e | DP2 EPLB | DP0 后置 barrier | 结果 |
| --- | --- | --- | --- | --- | --- | --- |
| connected-base-r1-20260915 | 无 | 30 秒 | 93.646 秒 | 53.871 秒 | 24.448 秒 | 51/51 |
| filter30-r1-20260915 | 有 | 30 秒 | 74.084 秒 | 34.282 秒 | 4.201 秒 | 51/51 |
| filter5-r1-20260915 | 有 | 5 秒 | 48.006 秒 | 34.238 秒 | 4.254 秒 | 51/51 |
| filter5-r2-20260915 | 有 | 5 秒 | 49.015 秒 | 34.381 秒 | 4.228 秒 | 51/51 |

每轮成功都包括原故障请求返回、DP0/1/2 降级推理、整节点 3 重启并 native rejoin、四个 DP 注册精度 oracle 和所属进程清理。仅增加过滤减少首请求约 19.56 秒；再缩短窗口首轮减少约 26.08 秒。两项合计首轮减少约 45.64 秒（48.7%），冷启动复跑为 49.02 秒，也通过 51/51。共享 GPU 与冷启动差异存在，这些是本次实测差值，不是稳定性能承诺。

5 秒窗口实际日志：2026-09-14 UTC 16:21:48.642 报告负向链路事件，16:21:53.652 窗口结束，约 5.010 秒。DP2 权重重载由对照的约 24 秒降到约 4 秒；DP0/1 等待 DP2 的后置 barrier 同步缩短，符合按需加载的预期。EPLB 前约 30 秒的协调等待与 EPLB 内约 30 秒的权重通信阶段是不同阶段，不能混称同一个窗口。

## 证据与重现

本地源码：work/ft-c376-qwen/source（对照）、filter-source（过滤）、window-source（过滤与 5 秒窗口）。各自独立 codex/debug/ft-c376-qwen-reload、codex/debug/ft-c376-qwen-filter、codex/debug/ft-c376-qwen-window5 分支。

运行命令模式：

```powershell
python skills/test-service/scripts/run-case.py --profile profiles/<profile>.local.env --case sglang/fault-kill-continue-whole-node-rejoin --name <run> --timeout 1200 --allow-busy-gpus
```

profile 分别为 ft-c376-qwen-base、ft-c376-qwen-filter、ft-c376-qwen-window5；远端任务和源码根均对应同名目录，端口分别 6210、6190、6180 起的 10 个端口。完整 artifact 位于 work/<profile>/artifacts/<run>/output，保留 result.json、fault-trigger-response.json、node0/1/2/3.log、node3-rejoin.log、精度及清理断言。work/ft-c376-qwen/results.json 从响应 e2e_latency 与 FTTIME 单调时钟解析耗时。

局部过滤验证覆盖缺失专家权重/scale、相邻专家号、其他层、非专家名称和空映射，通过；源码语法和 diff --check 通过。过滤函数提交可单独应用。短窗口提交仅用于本次诊断；当前验证范围不包含双 rank 故障、自暂停或 CUDA Graph，不由这四节点单故障结果推断它们的安全性。
