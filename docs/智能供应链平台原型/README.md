# 智能供应链平台 · 客户前台原型

将 `前台原型.zip` 完整解压后，在浏览器中打开解压目录内的 [index.html](index.html)。手机端使用底部导航，桌面端使用顶部导航。

## 交互与数据

- 在行情页搜索型号，选择系列或仓库库存条件，并按报价排序。点标签上的「×」只移除这一项，点「清除筛选」同时清空搜索、系列、库存条件和排序。
- 列表的全球参考价取各地区已知美元报价的最低值，详情页按地区展示并按样例汇率折算。库存 0 表示无货，暂无表示未提供数据。
- 资讯可按分类浏览，列表与正文展示关键词、来源、时间和独立配图。主图缺失时依次尝试另一张配图和默认配图。
- 企业看板依次展示企业简介、企业优势、荣誉资质、参展动态和业务概况。每项企业优势以图文卡片直接展示，Markdown 首图用作卡片封面，正文和其余图片完整显示。
- 点击资质或活动可以查看图文详情。活动按日期倒序排列，可按国内展会、海外展会和线上活动筛选。
- 两套原型各自带有 `company.js` 样例和 `markdown.js` 渲染器。维护公共样例或渲染行为时，同步更新两处副本。后台编辑仅在后台原型中生效。
- 原型模拟小程序导航、胶囊和安全区。所有数据均为样例，包括价格、汇率、库存、时间、用户身份和企业资料。「我的」中支付结算、开发票、物流、客服和售后五项服务仅展示占位提示，未接入后台。
- 产品图、资讯配图和企业场景沿用原型提供的 ImageGen 素材，仅作示意。行情页的芯片插画保存在 `assets/chip.svg`。

## 资讯来源

资讯为中文编辑短稿。以下链接用于内部核验。

- [NVIDIA 企业服务器](https://nvidianews.nvidia.com/news/nvidia-and-us-technology-leaders-make-agents-faster-and-safer)
- [Waymo 车载计算](https://waymo.com/blog/2026/12/waymoxamd/)
- [Supermicro DBox](https://ir.supermicro.com/news/news-details/2026/Supermicro-Launches-1U-All-Flash-DBox-Built-to-Run-the-VAST-AI-OS-Delivering-Nearly-3PB-of-High-Performance-Storage-for-Large-Scale-AI-and-Enterprise-Workloads/default.aspx)
- [以色列算力建设](https://nvidianews.nvidia.com/news/nvidia-and-partners-power-israels-ai-infrastructure-buildout)
- [EC2 C9a](https://newsroom.amd.com/news/6th-gen-epyc-power-amazon-ec2-c9a-instance-preview/)
- [Microsoft Helios](https://newsroom.amd.com/news/microsoft-running-workload-validation-amd-helios-rackscale-solution/)
- [BIS 远程访问规则](https://www.govinfo.gov/content/pkg/FR-2026-11-19/html/2026-23529.htm)
- [Neysa](https://newsroom.amd.com/news/neysa-scales-ai-infrastructure-india/)
- [Taalas](https://newsroom.amd.com/news/amd-completes-acquisition-taalas-advance-ai-inference-innovation/)
- [Vera Rubin 测试](https://blogs.nvidia.com/blog/mlperf-training-endpoints-vera-rubin/)
- [Lux](https://www.hpe.com/us/en/newsroom/press-release/2026/11/hpe-built-lux-ai-cluster-debuts-at-no-14-on-the-top500.html)
- [MI400](https://newsroom.amd.com/news/amd-advances-instinct-mi400-series-ai-scientific-computing/)
- [海关出口统计](https://cacs.mofcom.gov.cn/article/gnwjmdt/gn/202611/189732.html)
- [加征关税措施](https://gss.mof.gov.cn/gzdt/zhengcefabu/202611/t20261109_4004260.htm)
