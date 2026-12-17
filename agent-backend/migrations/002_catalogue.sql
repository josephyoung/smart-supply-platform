-- Only catalogue identities, descriptive copy and illustrations come from the supplied prototype.
INSERT INTO product(sku,name,series,intro,image) VALUES
 ('h100','H100 SXM','Hopper','用于数据中心 AI 训练与高性能计算的 SXM 加速模块。','/assets/h100.webp'),
 ('h200','H200 SXM','Hopper','面向大模型训练与推理的 SXM 加速模块。','/assets/product-h200.webp'),
 ('h100-pcie','H100 PCIe','Hopper','适用于数据中心服务器的 PCIe 加速卡。','/assets/product-h100-pcie.webp'),
 ('gh200','GH200','Hopper','将 Grace CPU 与 Hopper GPU 集成在同一计算模块，面向 AI 和科学计算。','/assets/product-gh200.webp'),
 ('b200','B200 SXM','Blackwell','面向多 GPU 系统的 SXM 加速模块。','/assets/product-b200.webp'),
 ('l40s','L40S','Ada Lovelace','用于数据中心推理、图形渲染与视频处理。','/assets/product-l40s.webp'),
 ('a100','A100 PCIe','Ampere','面向训练、推理与科学计算的 PCIe 加速卡。','/assets/product-a100.webp'),
 ('a100-sxm','A100 SXM','Ampere','用于多 GPU 计算系统的 SXM 加速模块。','/assets/product-a100-sxm.webp'),
 ('rtx6000','RTX 6000 Ada','Ada Lovelace','面向专业工作站的显卡，适用于可视化与渲染。','/assets/product-rtx6000.webp'),
 ('l4','L4','Ada Lovelace','面向服务器推理和视频工作负载的 PCIe 加速卡。','/assets/product-l4.webp')
ON CONFLICT DO NOTHING;
