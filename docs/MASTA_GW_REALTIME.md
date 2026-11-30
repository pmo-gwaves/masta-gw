# GW接入只负责交接天图

`bin/masta_watch_gw` 读告警、保存天图并写出 `request.json`，然后继续接收下一条告警。
它不操作望远镜，不下载MASTA图像，也不启动图像分析。这样白天等待和拍摄不会堵住Kafka接收。

## 本地回放

先按 [README](../README.md) 安装命令。

```bash
. ../../.venv/bin/activate
masta_watch_gw replay --output-dir outputs/masta_alert_replay \
  --local-json-file data/igwn_notice_examples/MS181101ab-preliminary.json
```

必须明确选择模式。 `replay` 读取指定的一份本地 JSON，允许模拟告警，读完退出，无需 Kafka 凭据。 `live` 持续订阅 Kafka，默认跳过模拟告警。在线演练时加 `--allow-kafka-mock`。
本地相对路径以运行时所在目录为基准。

## SCiMMA 实时入口

从 [SCiMMA](https://my.hop.scimma.org/) 下载 SCRAM 凭据 CSV。下面的依赖足够运行告警接收和天图预览。凭据导入一次。

```bash
. ../../.venv/bin/activate
python -m pip install -e . 'hop-client>=0.13,<1' 'six>=1.17' numpy astropy astropy-healpix matplotlib
hop auth add /path/to/scimma-credential.csv
masta_watch_gw live \
  --output-dir outputs/masta_live_alerts --allow-kafka-mock
```

`live` 订阅 `kafka://kafka.scimma.org/igwn.gwalert`。默认读取 Hop 配置，也可以用 `--credentials /path/to/auth.toml` 指定 Hop 的 TOML 凭据文件。首次运行从最新消息开始，之后用同一凭据的消费组从已提交的 offset 继续。保存交接文件后提交 offset，Ctrl-C 退出。接收真实告警时省略 `--allow-kafka-mock`。

## 事件与更新

每个 superevent 一个目录，保存最新的 `kafka_notice.json`、`request.json` 和原始 `skymap.fits`。先把新天图写到 `skymap.fits.tmp`，按需生成 `skymap.png`，再把临时 FITS 改成正式文件并发布请求。绘图失败时直接报错，上一份交接文件保留。
同一个事件的天图 FITS 字节、触发 UTC 和模拟标记一致时，`request_id` 保持一致。每次保存 `ready` 请求时都会写入 FITS。新旧 `skymap_sha256` 一致且 PNG 已存在时，直接沿用预览。
旧告警不覆盖新版。撤回时将请求标记为 `retracted`，保留最近一次的 FITS 和 PNG 供核查。分析端只使用状态为 `ready` 的请求。
只有相同天图像素但FITS元数据不同，当前仍视为不同输入，不做近似匹配。

SCiMMA 的 Avro 天图用原始字节传输。接收端把字节转成 Base64，存入同样的 `kafka_notice.json` 格式，再复用本地 JSON 回放的处理逻辑。`ready` 表示请求和天图已写到本地。预览和分析通过 `read_skymap()` 读取 HEALPix 数据。
O4统计与实时处理独立，保留在外层研究目录的 `talk/summarize_o4_high_profile.py`。

完整等待、模拟望远镜信号及FITS分析步骤见 [操作说明](MASTA_PIPELINE.md)。真正的跨望远镜传输协议待合作方确认。
