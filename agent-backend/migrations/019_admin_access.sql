-- No accounts or credentials are seeded. Use the local administrator CLI.
CREATE TABLE admin_user (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    username text UNIQUE NOT NULL CHECK (length(username) BETWEEN 1 AND 128 AND btrim(username)=username),
    display_name text NOT NULL,
    password_hash text NOT NULL,
    enabled boolean NOT NULL DEFAULT true,
    last_login_at timestamptz,
    last_login_ip inet,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    password_changed_at timestamptz NOT NULL DEFAULT now(),
    version bigint NOT NULL DEFAULT 1
);

CREATE TABLE admin_session (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id bigint NOT NULL REFERENCES admin_user,
    token_digest bytea UNIQUE NOT NULL CHECK (octet_length(token_digest)=32),
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL CHECK (expires_at > created_at),
    last_active_at timestamptz NOT NULL DEFAULT now(),
    revoked_at timestamptz,
    ip_address inet,
    user_agent text NOT NULL
);
CREATE INDEX admin_session_user ON admin_session(user_id,expires_at) WHERE revoked_at IS NULL;
CREATE INDEX admin_session_expiry ON admin_session(expires_at);

CREATE TABLE admin_role (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    code text NOT NULL UNIQUE,
    name text NOT NULL UNIQUE,
    description text NOT NULL DEFAULT '',
    enabled boolean NOT NULL DEFAULT true,
    is_system boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    version bigint NOT NULL DEFAULT 1,
    CHECK (code <> 'super_admin' OR (enabled AND is_system))
);
CREATE TABLE admin_permission (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    code text NOT NULL UNIQUE,
    name text NOT NULL,
    module text NOT NULL,
    description text NOT NULL,
    sort_order int NOT NULL
);
CREATE TABLE admin_user_role (
    user_id bigint REFERENCES admin_user ON DELETE CASCADE,
    role_id bigint REFERENCES admin_role ON DELETE RESTRICT,
    PRIMARY KEY(user_id,role_id)
);
CREATE INDEX admin_role_member ON admin_user_role(role_id,user_id);
CREATE TABLE admin_role_permission (
    role_id bigint REFERENCES admin_role ON DELETE CASCADE,
    permission_id bigint REFERENCES admin_permission ON DELETE RESTRICT,
    PRIMARY KEY (role_id,permission_id)
);

-- Each attempt reserves a slot before hashing. Never persist credentials here.
CREATE TABLE admin_login_attempt (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    username text NOT NULL,
    client text NOT NULL,
    attempted_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX admin_attempt_account ON admin_login_attempt(username,attempted_at);
CREATE INDEX admin_attempt_client ON admin_login_attempt(client,attempted_at);
CREATE INDEX admin_attempt_age ON admin_login_attempt(attempted_at);

CREATE TABLE admin_login_log (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id bigint REFERENCES admin_user,
    username text NOT NULL,
    event text NOT NULL CHECK (event IN ('login','logout')),
    ip_address inet,
    user_agent text NOT NULL,
    success boolean NOT NULL,
    failure_reason text,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX admin_login_time ON admin_login_log(created_at DESC,id DESC);
CREATE INDEX admin_login_user ON admin_login_log(username,created_at DESC);
CREATE INDEX admin_login_ip ON admin_login_log(ip_address,created_at DESC);

CREATE TABLE admin_operation_log (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id bigint REFERENCES admin_user,
    username text,
    module text NOT NULL,
    action text NOT NULL,
    resource_type text NOT NULL,
    resource_id text,
    method text NOT NULL,
    path text NOT NULL,
    result text NOT NULL CHECK (result IN ('success','denied','failed')),
    status_code smallint NOT NULL,
    ip_address inet,
    request_id uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX admin_operation_time ON admin_operation_log(created_at DESC,id DESC);
CREATE INDEX admin_operation_user ON admin_operation_log(user_id,created_at DESC);
CREATE INDEX admin_operation_module ON admin_operation_log(module,created_at DESC);
CREATE INDEX admin_operation_request ON admin_operation_log(request_id);

INSERT INTO admin_role(code,name,description,is_system) VALUES
 ('super_admin','超级管理员','全部管理权限，系统保留',true),
 ('operator','运营人员','维护业务资料并执行日常采集',true),
 ('viewer','只读人员','仅可阅读业务资料和采集记录',true)
ON CONFLICT (code) DO NOTHING;

-- One initial grant table. Subsequent role changes belong to administrators.
WITH catalog(code,name,module,description,sort_order,profile) AS (VALUES
 ('products.read','查看商品','商品与报价','商品详情、底价、库存、导入样例',10,'viewer'),
 ('products.write','维护商品','商品与报价','型号、系列和库存维护',11,'operator'),
 ('products.price','修改报价','商品与报价','底价和对客价',12,'operator'),
 ('products.import','导入商品报价','商品与报价','上传、预览和应用批量导入',13,'operator'),
 ('fx.read','查看汇率','汇率与参考价','当前汇率与历史记录',20,'viewer'),
 ('fx.write','维护汇率','汇率与参考价','美元及交叉汇率',21,'operator'),
 ('market.read','查看参考价','汇率与参考价','参考价、报价历史及区域规则',22,'viewer'),
 ('market.write','维护参考价','汇率与参考价','手工输入、清除或恢复自动价格',23,'operator'),
 ('market.rules','维护区域','汇率与参考价','区域及区域指令',24,'operator'),
 ('news.read','查看资讯','资讯管理','资讯、分类、来源及预览',30,'viewer'),
 ('news.write','编辑资讯','资讯管理','录入和编辑资讯',31,'operator'),
 ('news.publish','发布资讯','资讯管理','资讯上下架和直接发布',32,'operator'),
 ('news.categories','管理分类','资讯管理','维护分类及迁移关联资讯',33,'operator'),
 ('news.sources','管理来源','资讯管理','资讯来源与抓取指令',34,'operator'),
 ('company.read','查看企业看板','企业看板','查看各板块资料',40,'viewer'),
 ('company.write','维护企业看板','企业看板','维护简介、优势、资质、展会与业务',41,'operator'),
 ('media.read','查看媒体','媒体管理','媒体库、引用及 Markdown 预览',50,'viewer'),
 ('media.upload','上传媒体','媒体管理','图片上传及 Markdown 导入',51,'operator'),
 ('media.delete','删除媒体','媒体管理','删除未引用的上传图片',52,'operator'),
 ('collection.read','查看采集','采集中心','计划、任务、健康状态',60,'viewer'),
 ('collection.run','运行采集','采集中心','提交正式采集和预览',61,'operator'),
 ('collection.retry','重试采集','采集中心','重试可恢复任务',62,'operator'),
 ('collection.schedule','维护定时计划','采集中心','汇率、区域和来源计划',63,'operator'),
 ('collection.settings','全局采集设置','采集中心','读取和修改全局定时开关和预算',64,'admin'),
 ('collection.prompts','管理提示词','采集中心','查询、修改模块提示词及临时覆盖',65,'admin'),
 ('collection.usage','查看模型用量','采集中心','查询每日用量',66,'admin'),
 ('users.read','查看管理员','账号管理','管理员列表与详情',70,'admin'),
 ('users.create','新增管理员','账号管理','创建账号',71,'admin'),
 ('users.update','编辑管理员','账号管理','编辑显示名称、启用或停用账号',72,'admin'),
 ('users.reset_password','重置密码','账号管理','为其他账号重置密码',73,'admin'),
 ('users.assign_roles','分配角色','账号管理','替换账号关联角色',74,'admin'),
 ('users.revoke_sessions','强制退出','账号管理','撤销指定账号全部会话',75,'admin'),
 ('roles.read','查看角色','角色管理','角色列表、详情和权限目录',80,'admin'),
 ('roles.write','维护角色','角色管理','新增、编辑、删除及停用角色',81,'admin'),
 ('roles.assign_permissions','分配权限','角色管理','调整角色权限',82,'admin'),
 ('sessions.read','查看在线会话','在线会话','查询尚未过期的登录会话',90,'admin'),
 ('sessions.revoke','撤销会话','在线会话','使指定会话立即失效',91,'admin'),
 ('audit.login.read','查看登录日志','日志审计','登录、限频与退出记录',100,'admin'),
 ('audit.operation.read','查看操作日志','日志审计','管理操作记录及详情',101,'admin')
), installed AS (
    INSERT INTO admin_permission(code,name,module,description,sort_order)
    SELECT code,name,module,description,sort_order FROM catalog
    ON CONFLICT (code) DO NOTHING RETURNING id,code
)
INSERT INTO admin_role_permission(role_id,permission_id)
SELECT r.id,p.id FROM installed p JOIN catalog c USING(code)
CROSS JOIN admin_role r
WHERE r.code='super_admin'
   OR (r.code='operator' AND c.profile IN ('operator','viewer'))
   OR (r.code='viewer' AND c.profile='viewer')
ON CONFLICT DO NOTHING;
