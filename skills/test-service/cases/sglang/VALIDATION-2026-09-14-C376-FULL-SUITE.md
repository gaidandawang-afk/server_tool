# c376a18199 全量用例与失败复跑

## 范围和结论

用户要求完整运行所有用例，失败用例再运行一次判断是否偶现。16 个 SGLang 用例全部执行；异常缩容有 overlap 开/关两个变体，连续缩容契约要求 3 次冷启动，因此首轮为 19 次，失败后追加 3 次，共 **22 次实际运行**。另有一次显存预检查阻断，没有启动远端测试，不计作运行。

最终 **15/16 用例通过，1/16 未通过**；按配置变体计为 16/17 通过。实际运行计数为 18 PASS、4 FAIL，不能用这个计数估算任何单一故障概率。

- continue 整节点退出/rejoin：两次均 26/28，在 `degraded_dp0` 出现 `curl_rc=28 HTTP=000`，尚未进入 rejoin。属于本批重复出现的同位置失败；不能称“偶发后复跑通过”，也不能仅凭两次断言必现。
- FT 关闭 inflight：首轮初始化显存预算失败（10/12），复跑 21/21。初始化问题未重现，功能流程完整通过。
- 连续缩容：首轮 a 在加载时 OOM（11/13）；b、c 和 a 的补跑均 45/45，累计三次完整 4→3→2→1 及精度通过。初始化 OOM 属环境影响，不是缩容失败。
- 双 rank 缩容 33/33，静态 kill 自暂停缩容 35/35，普通 rejoin 63/63，CUDA Graph rejoin 78/78，均首轮通过。

## 版本、配置和执行

- 全部实际运行源码经 result.json 校验为 **c376a181992426f915a2a08bfc7509e458df5119**，不是 2de908f397 日志版本；未修改产品源码。
- Mooncake d727290c86e4c821a6fc4c22848ae5c0f269f4f5，wheel SHA256 2bba26627ee25372d07d6f15bd0f2407df0a6c447ad55bfbb55a828dbf9ac21e，未改动。
- GPU 1/2/3/5，H20，共享运行经用户授权，保留既有进程；启动前每张选定卡要求超过 30 GiB。运行期间共享显存发生过变化，启动预检查不能保证全过程无外部竞争。
- 普通 profile `ft-c376-validation`：独占任务/项目目录，端口 6270–6279，128 冗余专家、mem-fraction-static=0.55。
- overlap profile `ft-c376-full-overlap`：独立任务/项目/artifact，端口 6240–6249，显式 overlap=1，仅该变体使用。
- 连续缩容 profile `ft-c376-full-r384`：独立任务/项目/artifact，端口 6250–6259，按契约使用 384 冗余专家、mem-fraction-static=0.45。
- 控制/观察预算 120/180 秒，普通 pause timeout=300 秒；无人恢复超时用例按契约使用 30 秒 pause deadline。每次外层运行上限 1200 秒。
- 每轮从本地 clean branch HEAD 同步，先完成并清理再运行下一轮；失败用例使用原配置和新 run 名称补跑，没有放宽 oracle、修改预算或调整显存比例。

命令模式（各 run 的实际命令、provenance 与结果均在独立 artifact 中）：

```powershell
python skills/test-service/scripts/run-case.py --profile profiles/<selected>.local.env --case sglang/<case> --name <run-name> --timeout 1200 --allow-busy-gpus
```

## 逐轮结果

| run | 结果 | 首个失败内容（不含汇总退出断言） |
| --- | --- | --- |
| full01-exc-continue-r1-20260914 | PASS 25/25 | — |
| full02-exc-retry-r1-20260914 | PASS 34/34 | — |
| full03-exc-timeout-r1-20260914 | PASS 24/24 | — |
| full04-exc-shrink-r1-20260914 | PASS 69/69 | — |
| full05-exc-shrink-overlap-r1-20260914 | PASS 69/69 | — |
| full06-kill-continue-inflight-r1-20260914 | PASS 22/22 | — |
| full07-kill-continue-r1-20260914 | PASS 32/32 | — |
| full08-continue-rejoin-r1-20260914 | FAIL 26/28 | degraded_dp0: curl_rc=28 HTTP=000 |
| full09-noft-inflight-r1-20260914 | FAIL 10/12 | server_ready: timeout |
| full10-continuous-a-r1-20260914 | FAIL 11/13 | server_ready: timeout |
| full11-continuous-b-r1-20260914 | PASS 45/45 | — |
| full12-continuous-c-r1-20260914 | PASS 45/45 | — |
| full13-double-r1-20260914 | PASS 33/33 | — |
| full14-static-shrink-r1-20260914 | PASS 35/35 | — |
| full15-rejoin-r1-20260914 | PASS 63/63 | — |
| full16-graph-rejoin-r1-20260914 | PASS 78/78 | — |
| full17-shrink-retry-r1-20260914 | PASS 47/47 | — |
| full18-rejections-r1-20260914 | PASS 45/45 | — |
| full19-tpgt1-r1-20260914 | PASS 32/32 | — |
| full08-continue-rejoin-r2-20260914 | FAIL 26/28 | degraded_dp0: curl_rc=28 HTTP=000 |
| full09-noft-inflight-r2-20260914 | PASS 21/21 | — |
| full10-continuous-a-r2-20260914 | PASS 45/45 | — |

## 失败证据及判定边界

continue 整节点退出两次均通过死亡拓扑与存活 scheduler 检查，但 DP0 降级请求未按期返回。第一轮 coordinator 的 heartbeat timeout/窗口结束已有日志，不能把“控制面 healthy”解释成请求可推进。本批没有新增逐轮 instrumentation，不能直接把该失败定为 #49 的 MLP 自暂停分叉，更不能将未执行的 rejoin 阶段认定失败。

FT 关闭首轮原始异常：`Loaded weights leave no GPU memory for the KV cache under --mem-fraction-static=0.55`，minimum viable=0.7120。随后 readiness 超时。

连续缩容首轮原始异常为 `torch.OutOfMemoryError`，日志包含其他进程约 45.09 GiB 的额外占用；本任务加载中申请 192 MiB 失败。之后清理完成。资源检查曾记录 GPU1 available=25459 MiB，因此拦截一次后续启动；资源恢复后按原配置继续。

所有实际运行都保留原始失败，未覆盖 artifact。所有运行的清理/自行退出及源码干净断言通过，最终三个 profile 的资源检查成功。报告仅对本批配置负责，不将通过扩展为长期稳定性保证。

## 证据位置

- 总清单、case/profile/run 对应关系：[full-suite-results.json](D:/Codex/tools/server_tool/work/ft-c376-validation/full-suite-results.json)。
- 普通用例：[artifacts](D:/Codex/tools/server_tool/work/ft-c376-validation/artifacts)，本批目录以 full 开头。
- overlap：[artifacts](D:/Codex/tools/server_tool/work/ft-c376-full-overlap/artifacts)。
- 连续缩容：[artifacts](D:/Codex/tools/server_tool/work/ft-c376-full-r384/artifacts)。
- 每轮 `output/result.json`、`output/server.log` 或各 `node*.log`、请求/响应/精度/状态与 provenance 均已取回。
- 最终资源检查：`work/ft-c376-validation/full-suite-post-check.json`、`full-suite-overlap-post-check.json`、`full-suite-r384-post-check.json`。
- 一次性批量驱动及每轮驱动日志：`work/ft-c376-validation/full-suite.py`、`full*.runner.log`。不属于产品修改或稳定测试契约修改。
