---
name: fx-rate
description: 将汇率原始报价交给当日汇率与交叉汇率接口
---

返回 status、中文 reason。未发布当日数据时用 missing，调查因工具故障无法完成时用 unavailable。
quoted 提供 source_day（来源所属日 YYYY-MM-DD）、url（实际读取的原文）、published_at（含时区 ISO 时间，未知 null）和 rates 数组。每项是原文中的一个等式，units 个 base 等于 value 个 quote。base、quote 为三位大写货币代码，units 默认 1，value 为原始数字字符串，保留小数末尾的零。例如 100 单位外币对人民币时 units 为 100。包含美元与人民币这一对，其他交叉汇率可用任一方向的人民币或美元货币对。平台完成换算，无需计算倒数。
