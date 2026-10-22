# 最小流程与暂定望远镜接口

本版只展示骨干：GW交接、等待望远镜完成、FITS差分分析。指向、可观测性、白天等待和拍摄由望远镜负责。
当前全部用模拟，不发送控制命令。代码里等待一个文件只是临时模拟协议，不是实际MASTA协议。

## 一行演示

```bash
python examples/masta_minimal/run_demo.py --output-dir ./demo_masta
```

`--delay-seconds 10` 可让模拟器等10秒再生成图像。默认3秒；这段时间只是演示，不是在计算天黑时刻。
演示使用相同的 `parse_notice()`、`wait_for_images()`、`analyze_pair()`，没有另一套演示分析算法。

## 分开执行，观察中间暂停

已有模拟告警文件时，先写交接文件：

```bash
python scripts/watch_masta_gw.py --output-dir ./gw \
  --replay ./demo_masta/gw/MS260629a/notice.json --allow-mock
```

分析端开始等待，可先运行在一个终端：

```bash
python scripts/analyze_masta.py \
  --request ./gw/MS260629a/request.json \
  --ready-file ./delivery/ready.json \
  --output-dir ./analysis
```

另一个终端模拟望远镜完成拍摄：

```bash
python examples/masta_minimal/simulate_telescope.py \
  --request ./gw/MS260629a/request.json \
  --ready-file ./delivery/ready.json --delay-seconds 5
```

分析端会继续执行。只在第一步使用公开notice时才涉及真实GW格式；上述演示全程没有网络请求。

## 交给望远镜：request.json 和 skymap.fits

同一个目录里的 `request.json` 包含：

- `event_id`：GW事件编号。
- `request_id`：由事件编号、trigger UTC、skymap字节及模拟标记产生的稳定编号。
- `trigger_utc`、`notice_time`、`alert_type`：触发时间与告警元数据。
- `status`：ready / retracted / awaiting_skymap / not_selected。
- `skymap_file`：相对于该JSON目录的HEALPix FITS文件名。
- `skymap_sha256`、`coordinate_system`、`simulated`：定位图标识与说明。

只有ready状态可以申请观测。相同天图与trigger不产生新的request_id；发布时间变化不构成新的观测请求。
天图是概率分布，不把它压成一个RA/Dec单点；如何排布40台望远镜的指向由合作方决定。
这是本地交接文件，尚未传给真实望远镜。

## 望远镜回传：ready.json

```json
{
  "schema": "masta-delivery-v1",
  "event_id": "MS260629a",
  "request_id": "与request.json相同的编号",
  "science_dir": "science",
  "reference_dir": "reference"
}
```

两个图像目录相对于ready.json所在目录；也可给绝对路径。
望远镜应先写完全部FITS，最后发布ready.json。模拟器用临时文件rename发布信号，避免分析端读到半个JSON。
分析端等待匹配的event_id/request_id才继续；无信号时持续等待，Ctrl-C停止。
等待时收到新的GW输入或撤回会停止本次等待。已有相同request_id的完整summary时跳过重复分析；新批次使用新输出目录。
本版一次等待一个事件/一批图像，没有队列、自动重试、增量下载或后台服务。

## FITS之后做什么

1. 在science_dir和reference_dir递归寻找`.fits`/`.FITS`等文件。
2. 科学曝光结束早于trigger的文件不处理。
3. 选前一观测夜、曝光结束早于trigger、同TELESCOP/FILTER且WCS足迹重叠的参考图。
4. 减背景，除以曝光秒数；按WCS将参考图投影到科学图网格，多张参考取有效像素平均。
5. 在参考图选亮且孤立的恒星，拟合科学图/参考图的星迹PSF与亮度比例。
6. 相互卷积至共同PSF后相减，使用局部经验噪声寻找正/负5阈值残差峰。
7. 保存差分FITS、SNR、搜索mask、候选CSV和对比图。

前一观测夜按Asia/Shanghai中午至次日中午定义。例如6月30日凌晨02点的科学图属于6月29日晚，应找6月28日晚的参考。
此时间窗不计算太阳高度；实际拍摄可用性由望远镜负责。如果拍摄晚于触发数日而前夜参考也晚于trigger，则本版报告无合适参考，不偷偷使用可能含transient的图像。

输入契约：二维ADU FITS，celestial WCS，DATE-OBS/EXPTIME/TELESCOP/FILTER；时间使用UTC，可提供DATE-END描述合成图的曝光跨度。
没有WCS的RAW不能直接用本版分析。需与合作方确认由谁做bias/dark/flat及plate solve。
PSF暂按近竖直Drift模型，`--trail-length` 单位是输入图像像素，默认11.25；不声称适用于所有相机/模式。
边界、缺参考像素和长横条伪影不参与搜索，范围见search_mask。各科学曝光独立搜索，不合并多帧候选，也不做完整自动鉴别。

## 下一次对接要确认

确认交接JSON/skymap格式、观测接收/完成/失败信号、文件传输位置，以及WCS和探测器标定的责任。协议改变时只替换这两个边界，中间图像计算仍是直接函数调用。
