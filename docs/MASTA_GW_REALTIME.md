# GW接入只负责交接天图

`watch_masta_gw.py`：读告警 → 保存skymap → 输出request.json，随后继续接收下一条告警。
它不操作望远镜，不下载MASTA图像，也不启动图像分析。这样白天等待和拍摄不会堵住Kafka接收。

## 本地回放

```bash
python scripts/watch_masta_gw.py --output-dir ./gw \
  --replay data/igwn_notice_examples/MS181101ab-preliminary.json --allow-mock
```

无需凭据或网络（不加high-profile筛选时）。`--allow-mock`允许模拟事件；默认忽略MS/TS及MDC。
本地相对路径以运行时所在目录为基准。

## 真实Kafka入口

```bash
python scripts/watch_masta_gw.py --output-dir ./gw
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

`--high-profile-only`保留：查询公开GraceDB标签，仅ready且有HIGH_PROFILE时允许交接；没有定时重查，晚加标签需回放。
O4统计与实时处理独立，保留在外层研究目录的 `talk/summarize_o4_high_profile.py`。

完整等待、模拟望远镜信号及FITS分析步骤见 [操作说明](MASTA_PIPELINE.md)。真正的跨望远镜传输协议待合作方确认。
