# GW接入只负责交接天图

`watch_masta_gw.py`：读告警 → 保存skymap → 输出request.json，随后继续接收下一条告警。
它不操作望远镜，不下载MASTA图像，也不启动图像分析。这样白天等待和拍摄不会堵住Kafka接收。

## 本地回放

```bash
../../.venv/bin/python src/watch_masta_gw.py replay --output-dir outputs/masta_alert_replay \
  --local-json-file data/igwn_notice_examples/MS181101ab-preliminary.json
```

必须明确选择模式。 `replay` 读取指定的一份本地 JSON，允许模拟告警，读完退出，无需 Kafka 凭据。 `live` 持续订阅 Kafka，默认跳过模拟告警。在线演练时加 `--allow-kafka-mock`。
本地相对路径以运行时所在目录为基准。

## 真实Kafka入口

```bash
../../.venv/bin/python src/watch_masta_gw.py live --output-dir outputs/masta_live_alerts
```

此前已验证真实broker保留的模拟消息接收；本次迁移验证仅使用离线回放和模拟图像。

只从环境变量 `GCN_CLIENT_ID`、`GCN_CLIENT_SECRET` 读取凭据。没有本地凭据路径或硬编码secret。
订阅`igwn.gwalert`，在交接文件保存后提交offset；无有效offset时从最新消息开始。单实例运行，Ctrl-C退出。
错误直接报出，不自动重试。

## 事件与更新

每个superevent一个目录，保存最新的notice.json、request.json和skymap.fits。
相同sky map FITS字节、trigger UTC及simulated标记得到相同request_id，地图文件不重复改写。
旧告警不覆盖新版；撤回或缺天图时request不是ready。它不会被分析端作为新观测请求使用。
只有相同天图像素但FITS元数据不同，当前仍视为不同输入，不做近似匹配。

接收入口按 GCN 告警原样提取天图。FITS 结构和概率检查由读取天图的步骤调用 `read_skymap()`。在这里，`ready` 表示请求和天图已写到本地。
O4统计与实时处理独立，保留在外层研究目录的 `talk/summarize_o4_high_profile.py`。

完整等待、模拟望远镜信号及FITS分析步骤见 [操作说明](MASTA_PIPELINE.md)。真正的跨望远镜传输协议待合作方确认。
