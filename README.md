# 智能供应链平台

客户 H5、独立微信小程序和货主 Web 后台位于 [frontend](frontend/README.md)。可查看[构建、部署与小程序调试说明](frontend/README.md)和[前端联调验收记录](docs/frontend-acceptance.md)。

前端接入请阅读[前端接口文档](docs/frontend-api-guide.md)，可将 [OpenAPI 契约](agent-backend/openapi.json) 导入接口工具。当前服务位于 [agent-backend](agent-backend)，Python API、PostgreSQL 迁移和 Pi worker 的启动及测试命令见[后端运行手册](agent-backend/README.md)。

智能供应链平台面向英伟达算力硬件的客户和货主。客户可查看各型号的平台报价、国内外仓库库存和全球参考价，浏览行业资讯与企业信息。货主可在管理后台维护底价、库存、汇率和内容。

仓库包含[需求书](docs/spec.md)和两套静态原型。将仓库克隆或下载到本地后，在浏览器中打开对应的 `index.html` 即可预览。原型使用样例数据。

- [客户前台原型](docs/智能供应链平台原型/index.html)展示行情、资讯、企业看板和「我的」。
- [货主管理后台原型](docs/平台管理后台原型/index.html)展示商品报价、汇率与数据源、资讯管理和企业看板。
