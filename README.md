# oil-procurement
智能调油采购决策中心 · V3.3模型报告已接入

发布地址：https://ruipengw.github.io/oil-procurement/

V3.3价格目标采用挂牌价优先、成交价补缺，回测保持同一来源序列的两个端点，并分价格类型披露结果。

统一库存因子按山东优先、全国补缺选择；来源、观测日、方向及冲突在网页展示。缺少同口径报价时预测留空。

运行 `python scripts/publish_v33_report.py` 生成最近已完成北京时间20:00边界的严格模式报告。数据库或模型变更后，V3.3 report工作流重新生成 `data/v33-live-report.json`；页面无缓存读取main的报告。研究预测和采购库存安全计算分别展示，不改正式权重。
