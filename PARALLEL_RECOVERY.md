# Csmith / YARPGen 加速恢复

下面两个入口只接续各自已经生成完成的正式 run，不调用 API，不重新生成源码。原来的自动顺序队列已按用户要求暂停。

```bash
cd /mnt/c/ccode/fuzzing/compiler-fuzzing
bash scripts/resume_csmith_fast.sh
# 另一个终端：
bash scripts/resume_yarpgen_fast.sh
```

每个命令默认 2 个 worker，可以同时运行；两者共享全局 3 个测量槽位，并在可用内存低于 2304 MiB 时等待。单候选继续使用原 manifest 的 CPU、2 GiB 测量内存、编译超时、语言、编译器镜像和测量项目。最终覆盖率合并/导出独占三个共享槽位，使用原工具链、4 GiB 内存及单线程。

启动时会核验源码和原测评记录，打印 `CHECKED INPUTS`，然后显示 `READY ... committed ... remaining ...`。Csmith 从串行恢复状态中已提交的最新 profile 接续；YARPGen 从原测评保存的 profile 和记录接续。若中断时留下了晚于 profile 的未提交记录，它只会重做那一个未提交候选，原文件先备份。

每个 worker 单独累计覆盖率，绝不并发写同一个 aggregate。逐候选采用两个交替 profile 文件和原子 JSON 状态指针；最终只合并一次基线和每个 worker 最新 profile，防止重复计数。原生成记录和已提交测量保持不变。并行运行时间按 session 实际墙钟计入效率，不能把重叠的 worker 耗时简单相加。

需要暂停时按一次 Ctrl+C：停止分配新候选，等待当前已经开始的候选完成并写入检查点后退出。再次执行同一个命令即可恢复。不要同时运行旧的串行测评入口处理相同 run；运行锁会拒绝重复测评。新命令不会自动重启已暂停的后台顺序队列。

可选：单独运行一组时用 `--workers 3` 请求三个 worker；同时运行两组时默认各 2 个可避免一组长期占满所有槽位。也可用 `--workers 1` 降低资源占用。

```bash
# 只核验现有数据，不开始测量：
bash scripts/resume_csmith_fast.sh --check
bash scripts/resume_yarpgen_fast.sh --check
```

检查点位于各自 run 的 `metrics/parallel-recovery/<方法>/rep-0/`。完成后自动使用已验证的覆盖率恢复代码导出结果，并更新同一 run 的 `analysis/`，不与其他工具链或 study 的结果混算。

验证入口：`PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest tests -q`，以及 `python3 scripts/verify_parallel_measurement_recovery.py`。后者使用隔离测试夹具，检查先暂停一个候选、再并行接续、独立 profile 合并和真实覆盖率导出，不恢复用户的正式任务。
