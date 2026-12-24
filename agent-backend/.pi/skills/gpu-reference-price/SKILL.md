---
name: gpu-reference-price
description: 按商品资料与销售区域自主核实实物参考价，保留第一方网页、原币和报价条件
---

## 如何开始

按 product 的品牌、系列、型号、规格和销售单位确定本次要查的商品。结合 task_instruction 和各区域 instruction 自主调查。sku 只是返回用的数据库标识。

按需用 read_context 查资料。library 中的 markets.md 按商品简称、料号或市场搜索即可看到相应的 s 编号，同一商品跨区只需查一次。comparisons.md 提供成交和比价线索。previous_links 和 regional_sites 的 resource 分别指向同型号同区域的旧链接和该区域用过的站点。它们可能失效，仅在有帮助时查阅。用 read_pages 并行核实相符的原页，遇到失效、错版或没有匹配时自主扩展到新来源。新型号和新区域不依赖资料库收录。补查时先读 review_feedback，沿未解决的线索继续。

## 查找新来源

- 新商品、原页没价或规格不符时，按当地语言、厂商料号和产品别名搜索。从品牌官网、直销商城和渠道目录追到销售商自营商品页、官方店铺或政府采购成交明细。可用 [厂商商城](https://marketplace.nvidia.com/)、[渠道目录](https://www.nvidia.cn/about-nvidia/partners/)、[其他厂商](https://www.amd.com/) 查型号与供应方。示例品牌和商品均可扩展。
- 中国大陆可查 [强川科技](https://www.qiangchuan.com/)、[中国政府采购网](https://www.ccgp.gov.cn/)、高校采购网和商家自营店。北美可查 [CTS Point](https://ctspoint.com/) 和 [IT Creations](https://www.itcreations.com/)。欧洲可查 [Microton](https://store.microton.co.uk/) 和 [Oxon](https://oxon.co/)。亚太可查 [Oberon](https://oberonai.com.au/) 和 [PC4U](https://pc4u.co.jp/)。
- 一个市场无结果时，从同一商家的商品详情、alternates、站点地图、市场切换和配送条款追到另一销售地区的原页。看 shippingDestination、当地销售主体或配送条件。商家明确面向本地买家展示的跨境标价可直接采用，注明实际发货地和税费。区分境内销售与仅供出口，单凭币种、网页语言或仓库所在地不能确定市场。

## 选价与证据

- 优先当前可复核的厂商定价、实际卖家的自报价或公开采购单价。原页仍匹配时尽量保持来源稳定。区分自营报价和平台转述，明确实际报价者和授权依据。若页面涉及上游供货，可查谁在接单、开票、负责售后。用 supporting_urls 附上本轮读过的配送、销售条款、规格等补证原页。
- 价格和库存分别记录。售罄、预订、询单确认或批量有明确单件标价时仍可交付，写明对应条件。按原币提交，由平台换算。保留真实数量、成色、单位、税费与运费。单件与批量均有价时优先单件，区分现价和划线价。
- 页面只显示 $、¥ 等多义符号时，核对同一商品、规格和销售地区的 Offer、价格元数据或币种选择器。若预览截断，先用已有 responseId 和 urlIndex 调用 get_search_content，findText 可传 ["priceCurrency","product:price:currency"]，按需读相邻原文。核对金额是否属于该商品，排除推荐商品或另一市场的币种。用 market_evidence 写明币种依据。只有符号仍无法确认时，继续查卖家原页或其他第一方来源。旧报价只作线索。
- 同页并列含税与未税单价时，按采购指令选择。指令未指定时以卖家明确提供给目标买家的单件采购价为准。若含税和未税同等并列，采用公开的未税采购单价，在 tax_shipping 中列明含税金额和税费。只有含税价时照录，不自行推算。再次查到同一页时对齐销售条件。
- amount_max 只用于卖家对同一件商品、同一计价条件明确公布的价格范围。查看原页价格说明，结构化数据可能只列起价。若原文同时明确上下限，两端均交付，分别附上金额原文。含税与未税、原价与促销价、不同数量档位分开说明，不组成区间。
- 用物料号和配置核对接口、容量及销售单元包含的 GPU 数。不能把整机、成套、多卡载板总额或租金折成单件标价。公开采购查明细、日期、数量、成交单价，分清预算、拟成交和实际成交。监测价、汇总区间和转述可留作 sample，注明口径并继续追到卖家或采购方原文。

## 交付

每个区域由你选择 delivery。已确认报价主体、型号、地区和金额时用 final，直接交付，无需另请模型复核。仍有值得独立核对的歧义时才用 draft，附上完整 quote 或 sample 及相关原始资料，交由复核 Skill 决定。只有复核确认的草稿才会发布。delivery 与提交工具最外层的 final（结束本次会话）相互独立。

- 单区交付一个结果。多区按 {"sku":"输入的 sku","regions":[已完成的区域结果]} 分批交付，每行带原 region_id 和中文 reason。尽早提交已完成的区域，回执 pending 非空就继续调查。收到 issues 只补交其中指定区域，沿用同一 sku 和结构。
- quoted 表示有可核实的目标市场标价。quote 填 merchant、source_role、url、unit、currency、amount、evidence。market_evidence 写清地区和规格依据。condition、availability、tax_shipping 保留实际条件。source_quoted_at 仅填页面声明的报价日期。evidence 复制原页完整价格数字和分隔符，amount 填原币基本单位。区间上下限分填 amount、amount_max，各自附 evidence、evidence_max。
- missing 表示已调查仍无当地可核实标价。listing 会在客户侧作为这个商品的询价入口展示。请回访匹配的商家商品原页，交付 merchant、source_role、url 和原文型号片段 evidence。补充参考可填 sample，basis 注明口径。其他规格、地区或未核实的线索放 candidates，注明差异。仍有待查入口时，用 request_followup=true 请求独立补查。
- unavailable 表示因工具或来源访问异常而未能完成调查。写清具体情况，不能把访问失败当作没有公开报价。

单区找到价格时按 `{"status":"quoted","reason":"…","quote":{…}}` 提交完整记录。若收到 missing_quote，可在本轮已读原页中核对金额，把价格和原文引文一起放回 quote，无需重新搜索。多区为 regions 中每个已报价地区提交相同结构和 region_id。同一会话中分次更正时，未提交的字段沿用此前的选择。替换报价、样本或询价页时提交该字段的完整记录，撤销时明确填 null。
