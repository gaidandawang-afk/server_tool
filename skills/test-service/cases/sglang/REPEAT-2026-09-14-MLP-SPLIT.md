# MLP 分叉固定批次复测

用户要求增加复测以观察分叉发生频率。预先选择 5 次冷启动，保持原双 kill 用例，未修改产品逻辑、Mooncake 或参数。运行时间 UTC 2026-09-14 11:11:49 至 11:35:20。

## 固定条件

- 功能基线 c376a181992426f915a2a08bfc7509e458df5119；实际运行带逐轮日志的 2de908f3979dabbfeede3a315c91aa356ac931bf，不能算原提交的无 instrumentation 验证。
- Mooncake d727290c86e4c821a6fc4c22848ae5c0f269f4f5；wheel SHA256 2bba26627ee25372d07d6f15bd0f2407df0a6c447ad55bfbb55a828dbf9ac21e。
- profile ft-c376-split，GPU 1/2/3/5，TP/DP/EP=4，Graph/overlap 关闭，控制/观察预算 120/180 秒，mem-fraction-static=0.55。
- 用户授权本批共享运行；启动前每卡可用 70710 MiB，保留既有计算进程。每轮 runner 重做启动检查，记录独立 provenance、命令、日志和清理结果。
- 未加 UNHEALTHY 门槛，保留原命令时序以测现有问题。

## 结果

| run 后缀（均 split-repeatNN-20260914） | 断言 | DP0/DP3 lost=True 的 MLP 序号 | 两端判断间隔 | 分类 |
| --- | --- | --- | --- | --- |
| 01 | 33/33 | 79/79 | 17.521 ms | 未观察到分叉 |
| 02 | 33/33 | 87/87 | 13.424 ms | 未观察到分叉 |
| 03 | 33/33 | 25/25 | 13.399 ms | 未观察到分叉 |
| 04 | 33/33 | 45/45 | 11.301 ms | 未观察到分叉 |
| 05 | 10/12 | 未进入故障注入 | 不适用 | 初始化失败，排除分叉分母 |

前四轮均通过 DP0/DP3 精度 oracle。第五轮原始错误为 Loaded weights leave no GPU memory for the KV cache under --mem-fraction-static=0.55，日志给出 minimum viable=0.5591；随后 server_ready 超时。没有发生测试 kill，没有 MLP 判断记录，不能归为分叉或无分叉。未更改参数补跑。

本批是 **5 次启动、4 次有效故障试验、0 次观察到分叉**，不是 5 次故障试验全成功。样本不足以估计可靠概率，不能解释为分叉概率为零。此前同一日志提交的 mlp-decisions-r1-20260914 明确复现一次；如仅列历史计数为有效 5 轮中 1 次，但不是同一预先固定批次的频率估计，不与其他提交的失败混算。

## 复现与证据

每个 NN 从 01 到 05，顺序执行（前一轮已结束并清理）：

```powershell
python skills/test-service/scripts/run-case.py --profile profiles/ft-c376-split.local.env --case sglang/fault-kill-pause-double-scale-down --name split-repeatNN-20260914 --timeout 900 --allow-busy-gpus
python work/ft-c376-split/analyze_decisions.py work/ft-c376-split/artifacts/split-repeatNN-20260914
```

各轮完整 artifact 位于 [artifacts](D:/Codex/tools/server_tool/work/ft-c376-split/artifacts)，独立目录包含 output/result.json、output/server.log、逐请求输出及 decision-analysis.json。成功和失败轮均已取回；所有轮次进程组清理、源码干净断言通过。

最终资源检查 [post-repeat-check.json](D:/Codex/tools/server_tool/work/ft-c376-split/post-repeat-check.json)；共享显存占用较开始变化，不能假设实验环境负载恒定。没有清理或控制其他用户的计算进程。
