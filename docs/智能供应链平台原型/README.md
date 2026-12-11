# 智能供应链平台

本地打开 `index.html`。交接时保留同层 `assets/` 文件夹。页面和图片可离线查看。样例价格、库存与企业图表仅用于原型。图片为提供的 ImageGen 素材，包括 H100 产品图、14 张资讯封面和六张企业场景图。

隔离环境可在手机 390px 和桌面 1440px 检查四个栏目。重点查看 H100 详情的主图、单价与两仓库存，资讯的重点卡与后续网格，企业的两组图库及图表，以及服务的五项静态文字。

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

## 手机行情卡片与资讯正文图

手机行情在 850px 以下使用双列图文卡片，桌面保留原型号网格。每款型号有独立配图，详情可点按放大。10 款型号的图片均离线可用。资讯正文在导语和后续段落之间放入独立配图，封面保持原图。

新增素材由内置 ImageGen 生成，两套拼版分别使用暖灰背景的九款硬件产品图，以及和十四篇正文对应的服务器、车载计算、存储、机房、测试与贸易等场景。产品图是形态参考，正文图是主题配图，均非实物库存或报道现场照片。裁切后以独立 WebP 存于 `assets/product-*.webp` 和 `assets/body-*.webp`。

通过 `index.html` 离线复核。320px 和 390px 检查行情卡片的宽度及系列、库存文字，1440px 检查桌面型号布局。任选资讯卡片进入正文，在两段之间核对配图，返回应恢复该卡片焦点。全部图片已解码检查，实际浏览器排版由隔离环境复核。
