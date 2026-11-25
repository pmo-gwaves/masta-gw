# MASTA 顺序流程与本地 FITS 入口

用用户修改的 `examples/masta_api/find_masta_images.ipynb` 作为阅读样板。按读入、筛选和处理、写结果的顺序组织脚本。图像步骤集中在 `analyze_masta.py` 的逐帧循环，`subtract_masta.py` 把星位对齐、流量比例、PSF匹配、差分、掩膜和候选搜索依次展开。现有与模拟器共用的 PSF、WCS 和 HEALPix 计算仍各自独立。

现在有两种输入。已有 FITS 用 `--science`、`--reference`、`--trigger-utc`。接 GW 观测交付时用 `--request`、`--ready-file`。两种输入走同一个 `analyze()`，只在第二种模式核对请求号并保存原始定位图。候选目录的字段与科学产品保持兼容。`summary.json` 增加 UTC 触发时间和完成分析的图像数，便于区分零候选与没有成功分析的帧。

保留时间、WCS、参考先于触发、掩膜和配准等影响结果的检查。坏帧记录状态后继续。请求文件以临时文件原子替换，回执触发分析时再次确认当前请求编号。可重复的观测输入和天图校验规则不变。

全幅像素处理的两个等价改写：估算空白噪声时，仅在各恒星椭圆覆盖的区域修改遮罩。用于横向伪影的矩形膨胀用同尺寸极大值滤波。直接比较随机星场（含靠近边缘的星）和边界伪影掩膜均逐像素一致。报告候选位置时把 WCS 坐标显式转成 ICRS。参考平均复用已有数组，预览图以抽样像素绘制。

## 回归证据

从 `/Users/yfwang/gwaves/Multimessenger/src/masta-gw` 运行。产物在 `outputs/masta_pipeline_refactor_20261124/`，源代码使用当前工作树。基线在改动前生成，使用同一版本模拟器和随机种子。

```bash
MPLCONFIGDIR=/tmp/masta-matplotlib ../../.venv/bin/python examples/masta_minimal/run_demo.py --delay-seconds 1 --output-dir outputs/masta_pipeline_refactor_20261124/baseline > outputs/masta_pipeline_refactor_20261124/baseline.log 2>&1
MPLCONFIGDIR=/tmp/masta-matplotlib ../../.venv/bin/python examples/masta_minimal/run_demo.py --delay-seconds 1 --output-dir outputs/masta_pipeline_refactor_20261124/handoff_final > outputs/masta_pipeline_refactor_20261124/handoff_final.log 2>&1
MPLCONFIGDIR=/tmp/masta-matplotlib ../../.venv/bin/python scripts/analyze_masta.py --science outputs/masta_pipeline_refactor_20261124/baseline/delivery/science --reference outputs/masta_pipeline_refactor_20261124/baseline/delivery/reference --trigger-utc 2026-06-29T15:06:58Z --output-dir outputs/masta_pipeline_refactor_20261124/local_final > outputs/masta_pipeline_refactor_20261124/local_final.log 2>&1
MPLCONFIGDIR=/tmp/masta-matplotlib ../../.venv/bin/python -m unittest discover -s tests -p 'test_masta*.py' > outputs/masta_pipeline_refactor_20261124/tests_final.log 2>&1
```

28项测试通过。两种入口的完整回放都与原基线逐行一致（路径比较使用文件名，24条候选），12个 FITS 产品逐字节一致。完整交付模式的请求 JSON、天图字节和模拟真值也一致。混合批次测试中，第一帧缺WCS，记录错误后仍成功完成后两帧。本地及交付两种入口的候选表相同。结果汇总在 `validation.json`。

另跑过公开模拟告警的分步 CLI 路径。先运行 `../../.venv/bin/python scripts/watch_masta_gw.py --output-dir outputs/masta_pipeline_refactor_20261124/public_notice --replay data/igwn_notice_examples/MS181101ab-preliminary.json --allow-mock`，随后运行：

```bash
MPLCONFIGDIR=/tmp/masta-matplotlib ../../.venv/bin/python scripts/analyze_masta.py --request outputs/masta_pipeline_refactor_20261124/public_notice/MS181101ab/request.json --ready-file outputs/masta_pipeline_refactor_20261124/public_notice_delivery/ready.json --output-dir outputs/masta_pipeline_refactor_20261124/public_notice_analysis > outputs/masta_pipeline_refactor_20261124/public_notice_analysis.log 2>&1
```

另一进程执行 `../../.venv/bin/python examples/masta_minimal/simulate_telescope.py --request outputs/masta_pipeline_refactor_20261124/public_notice/MS181101ab/request.json --ready-file outputs/masta_pipeline_refactor_20261124/public_notice_delivery/ready.json --delay-seconds 1`。此路径也完成两张图差分。EP261015b 原图仍显示覆盖未知，核验 WCS 副本显示位于视场外。

## 真实像素背景上的注入控制

复用本地 6 月 29 日冷湖 6 号相机 RAW 和先前的盲解 WCS。1536²裁块和8120²全幅各做一次。图像共享同一张实拍底图，分别加独立噪声和不同PSF的人工恒星，参考时间用模拟的前夜。在科学图注入30000 ADU，按曝光时间折算为5999.71 ADU/s。两个控制输入的 `truth.json` 记录文件、切片和种子，`SIMULATE` 标明数据用途。1536²的初次生成逐像素计算模型，8120²生成改为仅在61×25的PSF窗口内注入。

| 控制图像 | 位置误差 | 回收 ADU/s | 相对误差 | 候选数 |
| --- | --- | --- | --- | --- |
| 1536² | 0像素 | 6126.41 | +2.11% | 5 |
| 8120² | 0像素 | 5944.60 | −0.92% | 85 |

全幅实际命令如下：

```bash
../../.venv/bin/python outputs/masta_pipeline_refactor_20261124/make_real_background_control.py --full-frame > outputs/masta_pipeline_refactor_20261124/full_frame_control.log 2>&1
MPLCONFIGDIR=/tmp/masta-matplotlib /usr/bin/time -l ../../.venv/bin/python scripts/analyze_masta.py --science outputs/masta_pipeline_refactor_20261124/full_frame_input/science.fits --reference outputs/masta_pipeline_refactor_20261124/full_frame_input/reference.fits --trigger-utc 2026-06-29T15:06:50Z --output-dir outputs/masta_pipeline_refactor_20261124/full_frame_injection >> outputs/masta_pipeline_refactor_20261124/full_frame_control.log 2>&1
```

程序完成一帧，计时器给出32.09秒墙钟时间。`time -l`随后读取macOS内核统计被沙箱限制，外层计时命令退出码1。已通过 `summary.json`、科学FITS和注入对应行确认程序完成。该测试只是本机这对控制图的耗时。真实模板和独立科学曝光仍待配对校验，85条差分峰也不能作为实拍误报率。
