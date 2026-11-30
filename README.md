# MASTA 光学后随 pipeline

在 `src/masta-gw/` 目录激活环境，安装依赖和 `masta_watch_gw` 命令。

```bash
. ../../.venv/bin/activate
python -m pip install -r requirements.txt -e .
```

开发时直接运行 `./bin/masta_watch_gw`，保存后即可运行新版。想直接输入 `masta_watch_gw` 时，可在当前终端执行 `export PATH="$PWD/bin:$PATH"`。

## 接收GW trigger

```bash
./bin/masta_watch_gw replay \
  --local-json-file data/igwn_notice_examples/MS181101ab-preliminary.json \
  --output-dir outputs/masta_alert_replay

./bin/masta_watch_gw live --output-dir outputs/masta_live_alerts
```

`replay` 读本地告警，`live` 持续接收 SCiMMA 告警，凭据配置见[实时接入](docs/MASTA_GW_REALTIME.md)。

输出文件： `request.json`、`kafka_notice.json`，以及告警附带的 `skymap.fits` 和对应的 `skymap.png`。

## 分析已有 FITS

```bash
python src/analyze_masta.py \
  --science outputs/masta_demo_quickstart/delivery/science \
  --reference outputs/masta_demo_quickstart/delivery/reference \
  --trigger-utc 2026-06-29T15:06:58Z \
  --output-dir outputs/masta_local_analysis
```

可把示例路径换成自己的科学图和参考图。先看 `summary.json` 和 `candidates.csv`，每帧的差分 FITS 和 `comparison.png` 在对应的子目录。
