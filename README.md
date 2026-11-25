# MASTA 光学后随 pipeline

已有科学图和参考图时，直接用 `src/analyze_masta.py` 做配准、差分和候选搜索。收到 GW 告警时，可以先用 `src/watch_masta_gw.py` 写出观测请求，再等望远镜交付图像，走同一套分析。

## 先跑一次完整回放

命令均在 `src/masta-gw/` 目录执行。使用工作区外层的 `.venv`。

```bash
../../.venv/bin/python examples/masta_minimal/run_demo.py \
  --output-dir outputs/masta_demo_quickstart
```

回放模拟一次 GW 告警、望远镜交付和两张图的差分。可对照 `delivery/truth.json` 与 `analysis/candidates.csv`。每次运行用一个新的输出目录。依赖集中在 `requirements.txt`。

## 分析已有 FITS

`--science`、`--reference` 各接收一个 FITS 文件或图像目录。`--trigger-utc` 写事件时间，末尾的 `Z` 表示 UTC。

```bash
../../.venv/bin/python src/analyze_masta.py \
  --science outputs/masta_demo_quickstart/delivery/science \
  --reference outputs/masta_demo_quickstart/delivery/reference \
  --trigger-utc 2026-06-29T15:06:58Z \
  --output-dir outputs/masta_demo_local_replay
```

把两个输入路径换成实际图像即可。科学图和参考图需要二维 FITS、celestial WCS、`DATE-OBS`、`EXPTIME`、`TELESCOP` 和 `FILTER`。程序选择同相机同滤镜、覆盖重叠、曝光在触发前结束的前一观测夜参考图。观测夜按北京时间中午到次日中午划分。

先看 `summary.json` 中每帧是否完成分析，再看 `candidates.csv`。每张成功分析的图有一个子目录，里面有对齐图、差分图、信噪比、有效搜索区域和 `comparison.png`。候选是正负残差峰，通量为相对差分 ADU/s。图像缺 WCS 或缺参考时，结果里会记录对应状态。

可用 `inspect_masta.py` 单独查 FITS 时间、WCS、目标点覆盖和背景。`--target RA DEC` 使用 ICRS 十进制度，`--headers-only` 只读文件头。

## 收到 GW 告警后运行

```bash
../../.venv/bin/python src/watch_masta_gw.py replay \
  --local-json-file data/igwn_notice_examples/MS181101ab-preliminary.json \
  --output-dir outputs/masta_alert_replay

../../.venv/bin/python src/analyze_masta.py \
  --request outputs/masta_alert_replay/MS181101ab/request.json \
  --ready-file outputs/masta_delivery/ready.json \
  --output-dir outputs/masta_alert_analysis
```

上面的第二条命令等待与请求编号匹配的 `ready.json`。分步模拟交付命令和字段见 [交接说明](docs/MASTA_PIPELINE.md)。Kafka 运行方式见 [实时接入](docs/MASTA_GW_REALTIME.md)。实际观测调度、曝光和传输由望远镜端负责，正式交付协议待对接。

## 顺着代码读

1. `analyze_masta.py` 读输入，逐帧选参考、分析、写结果。
2. `masta_images.py` 读曝光时间和 WCS，扣背景、除曝光时间、把参考图投影到科学图网格。
3. `subtract_masta.py` 用多颗孤立星对齐图像，匹配 PSF、做差分，按局部噪声找残差。
4. `masta_psf.py` 是星迹模型，`masta_skymap.py` 读取 GW 的 HEALPix 概率天图。

星迹模型针对近竖直 Drift 图像。原始数据的仪器校准、星表核验 WCS、测光零点和实测深度是后续检验。档案查询另见 [MASTA API 示例](examples/masta_api/README.md)，科学任务见 [四个科学方向](docs/MASTA_SCIENCE_PLAN.md)。

## 测试

```bash
../../.venv/bin/python -m unittest discover -s tests -p 'test_masta*.py'
```
