-- 仅为未维护过的企业看板填入原型样例，保留已编辑或主动清空的看板。
DO $seed$
BEGIN
    IF EXISTS (SELECT 1 FROM audit WHERE resource = 'company')
       OR EXISTS (SELECT 1 FROM company WHERE markdown <> '' OR section NOT IN ('intro','overview'))
    THEN
        RETURN;
    END IF;

    UPDATE company SET markdown = '我们为算力中心、科研院所和企业采购团队提供 GPU 及服务器。从选型、核对库存到设备验收，采购团队可按项目进度安排分批交付。' WHERE section = 'intro';
    UPDATE company SET markdown = '**主营产品**　数据中心 GPU、推理加速卡、服务器整机及配套组件。

**服务客户**　算力中心、科研院所、企业研发团队及系统集成商。

**仓储物流**　按交付地点协调国内仓与海外仓，支持分批发货和到货验收。

**技术服务**　核对设备配置、机柜空间与供电条件，协助完成现场交接。' WHERE section = 'overview';

    INSERT INTO company(section, title, markdown, icon, sort, date, type, place) VALUES
        ('credentials', '营业执照', '**登记信息（样例）**

- 企业名称：示例智能供应链有限公司
- 登记地：广东省深圳市
- 经营范围：计算机设备销售、供应链管理及技术服务', 'building', 1, NULL, NULL, NULL),
        ('credentials', '经销授权', '**产品经销授权（样例）**

授权范围包括服务器整机、计算加速卡及配套组件。

采购前可按产品型号核对授权范围和有效期。', 'award', 2, NULL, NULL, NULL),
        ('credentials', '质量管理', '**质量管理体系认证（样例）**

覆盖设备采购、到货检验、仓储和交付验收。

![设备到货检验](assets/inspection.webp)', 'shield', 3, NULL, NULL, NULL),
        ('credentials', '海关备案', '**进出口货物收发货人备案（样例）**

备案主体为示例智能供应链有限公司。相关资料用于跨境批次的单证核对。', 'globe', 4, NULL, NULL, NULL),
        ('credentials', '行业荣誉', '**供应链协作奖（样例）**

获奖项目为算力中心分批交付项目，涵盖多仓协调、设备复核与现场交接。', 'trophy', 5, NULL, NULL, NULL),
        ('credentials', '信息安全', '**信息安全管理体系认证（样例）**

覆盖采购文件、交付清单和客户资料的访问管理与归档。', 'lock', 6, NULL, NULL, NULL),
        ('exhibitions', '算力基础设施展', '现场演示 GPU 服务器上架前的配置检查和机柜布线。

![算力设备展台](assets/exhibit.webp)', NULL, 1, '2026-11-12', '国内展会', '深圳 · 3 号馆 A12'),
        ('exhibitions', '亚太数据中心展', '与海外仓合作伙伴介绍跨境运输、到货检查和分批交接流程。

![展台机架讲解](assets/rack.webp)', NULL, 2, '2026-09-23', '海外展会', '新加坡 · B07 展位'),
        ('exhibitions', '推理服务器选型分享会', '围绕显存容量、功耗和机箱空间，演示如何从推理任务的并发需求整理设备清单。', NULL, 3, '2026-07-16', '线上活动', '线上直播'),
        ('exhibitions', '人工智能应用博览会', '展出面向科研训练和企业推理的服务器方案，现场解答扩容和设备兼容性问题。', NULL, 4, '2026-05-21', '国内展会', '上海 · 2 号馆 C21'),
        ('strengths', '按配置逐项核验', '交付前逐台核对型号、显存和设备序列号，随货提供验收清单。

### 核验内容

- 对照采购清单确认整机与加速卡配置
- 记录设备序列号及配件数量
- 将差异项单独列出，确认后再安排发货

![设备检验](assets/inspection.webp)', 'shield', 1, NULL, NULL, NULL),
        ('strengths', '国内外仓协同发货', '根据两仓现货和项目工期拆分批次，让先到的设备先投入部署。

每批次单独列明发货仓、型号、数量和到货安排，方便项目负责人核对。

![仓库货架](assets/warehouse.webp)', 'warehouse', 2, NULL, NULL, NULL),
        ('strengths', '交付资料随设备移交', '设备清单、检验记录和签收凭证按批次归档，便于运维团队查找。

后续增购或维护时，可按设备序列号查阅原配置与交接记录。

![交接现场](assets/handover.webp)', 'bill', 3, NULL, NULL, NULL);
END $seed$;
