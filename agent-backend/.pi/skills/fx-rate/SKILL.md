---
name: fx-rate
description: 将汇率原始报价交给当日汇率与交叉汇率接口
---

先看任务是否指定 cross_currency。指定时只执行单币种补查，主表已经入库，管理端要求的全表采集已由主任务完成。本次无需再查主表。未指定时执行当日美元汇率任务。

交付银行或发布机构的原始页面。原站直读困难时可以使用网页插件的备用读取通道，仍以实际读到的原始网址为准。网页存档、第三方转述、搜索摘要仅用于发现线索。

## 当日美元汇率

常规采集直接读取中国外汇交易中心 https://www.chinamoney.com.cn/r/cms/www/chinamoney/data/fx/ccpr.json 或中国人民银行 https://www.pbc.gov.cn/ 当日公告。不同日期、报价方向和发布口径分别核实。[中国货币网中间价栏目](https://www.chinamoney.com.cn/chinese/bkccpr/index.html?tab=2) 可用于核对发布口径和历史日期。栏目为动态页面，读不到数字时用上面的官方原始数据。用实际发布者的原始链接，搜索摘要仅作线索。

先核对原始数据的 lastDate 和任务日期。日期相符时，尽量从同一份表一次提交可读的货币对，保留每百单位和反向标价。若仍为上个发布日，可在央行公告核对更新。已确认当日尚未发布时直接交付 missing，注明原始页面和最新发布日期，避免反复搜索同一公告或用银行买卖价替代中间价。沿用历史汇率和安排重试由平台处理。

## 单独补查 cross_currency

这类任务是主表缺少的币种。直接并行打开中国银行官方外汇牌价 https://www.boc.cn/sourcedb/whpj/index.html 和 https://www.bankofchina.com/sourcedb/whpj/ 。可用 fetch_content 的 raw 模式核实原始表格，在 get_search_content 中按中文币名找该行。也可查该币种央行或银行发布的对美元或人民币的当日原始牌价。

核对表头、牌价单位、发布日和时区。可打开[中国银行外汇牌价完整表](https://www.boc.cn/sourcedb/whpj/index.html)，使用中行折算价，保留原页每 100 单位等式。不要提交自行折算的数值。只提交目标币种的一条原始等式和实际读到该数字的官方 URL，不要把某一网站的数字与另一个网站的地址拼接。注明口径。平台保留已采用的美元汇率。

## 交付

返回 status、中文 reason。未发布当日数据时用 missing，调查因工具故障无法完成时用 unavailable。
quoted 提供 source_day（来源所属日 YYYY-MM-DD）、url（实际读取的原文）、published_at（含时区 ISO 时间，未知 null）和 rates 数组。每项是原文中的一个等式，units 个 base 等于 value 个 quote。base、quote 为三位大写货币代码，units 默认 1，value 为原始数字字符串，保留小数末尾的零。例如 100 单位外币对人民币时 units 为 100。常规采集包含美元与人民币这一对，其他交叉汇率可用任一方向的人民币或美元货币对。平台完成换算，无需计算倒数。
