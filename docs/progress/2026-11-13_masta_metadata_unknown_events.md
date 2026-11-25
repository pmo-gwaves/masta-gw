# 纯元数据复查此前未知定位记录

用户要求用当前新版find_images.py重新查询Fermi、SVOM、EP中此前仍未知的记录，仅元数据，不读取FITS。输入为2026-11-12无上限文件头复查最终仍未知的19条定位记录（9/6/4）。EP的两条EP260602b定位保留分别计算。未修改用户在本轮前将入口展开为顶层顺序代码的改动，通过subprocess直接调用当前入口，源码前后SHA256一致。

2026-11-13北京时间10:17:40至10:19:39，4路并发完成38个时间窗查询。触发前10分钟/后40分钟、冷湖全部设备、API偏移0和−8小时；查询全部成功。按定位内的archive_id合并两个偏移重复记录。

最终档案足迹覆盖0条定位，19条全部仍未知。未知候选均因rarange/decRange缺失或退化，不能当作没有图像。只查询元数据，不访问图像URL，未核验FITS UTC。报告、原始API元数据、各子进程实际参数及日志在outputs/masta_metadata_unknown_events_20261113/。

实际入口和命令（本机VPN，cwd=/Users/yfwang/gwaves/Multimessenger）：

```bash
/Users/yfwang/gwaves/Multimessenger/.venv/bin/python /Users/yfwang/gwaves/Multimessenger/src/masta-gw/outputs/masta_metadata_unknown_events_20261113/query_unknown_events.py > /Users/yfwang/gwaves/Multimessenger/src/masta-gw/outputs/masta_metadata_unknown_events_20261113/run.log 2>&1
```

每个事件/偏移调用find_images.py的完整参数保存在对应command.json；summary.json记录脚本SHA256。当前入口不暴露main函数，未为批查恢复封装或改动用户代码。
