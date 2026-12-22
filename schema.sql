-- AI 生产系统 v0.1 数据库（Cloudflare D1，cf2）
-- 原则：完成记录(logs)只增不改；撤销 = 追加一条反向记录并把原记录标 undone；月统计只算 kind='done' AND undone=0

CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT UNIQUE NOT NULL,
  name TEXT NOT NULL,
  role TEXT NOT NULL,              -- admin 管理员 | boss 老板(只读) | tech 技术/设计 | worker 工人 | screen 车间大屏(只读)
  trades TEXT NOT NULL DEFAULT '[]', -- 工人可勾选的工种代码 JSON 数组
  pw TEXT NOT NULL,                -- pbkdf2$迭代$salt$hash
  must_change INTEGER NOT NULL DEFAULT 0,
  active INTEGER NOT NULL DEFAULT 1,
  created INTEGER, last_login INTEGER
);
CREATE TABLE IF NOT EXISTS sessions(
  h TEXT PRIMARY KEY, user_id INTEGER NOT NULL, expires INTEGER NOT NULL, created INTEGER, ua TEXT
);
CREATE TABLE IF NOT EXISTS login_fail(username TEXT, ts INTEGER);
CREATE INDEX IF NOT EXISTS ix_lf ON login_fail(username, ts);

-- 工种（也是清单的分类）。price=计件单价，price_type: piece 元/件 | kg 元/公斤
CREATE TABLE IF NOT EXISTS trades(
  code TEXT PRIMARY KEY, name TEXT NOT NULL, seq INTEGER NOT NULL DEFAULT 0,
  price REAL NOT NULL DEFAULT 0, price_type TEXT NOT NULL DEFAULT 'piece',
  is_laser INTEGER NOT NULL DEFAULT 0, outsourced INTEGER NOT NULL DEFAULT 0, active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT);

CREATE TABLE IF NOT EXISTS projects(
  id INTEGER PRIMARY KEY AUTOINCREMENT, code TEXT UNIQUE NOT NULL, name TEXT NOT NULL,
  customer TEXT, due TEXT, status TEXT NOT NULL DEFAULT 'active', created INTEGER
);
CREATE TABLE IF NOT EXISTS assemblies(
  id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER NOT NULL, code TEXT NOT NULL, name TEXT NOT NULL,
  sets INTEGER NOT NULL DEFAULT 1,
  model_type TEXT,                 -- js(手工建模,/m/<ref>.js) | spec(AI生成的JSON,存R2)
  model_ref TEXT, model_ver INTEGER NOT NULL DEFAULT 0, note TEXT, drawing_key TEXT,
  UNIQUE(project_id, code)
);
CREATE TABLE IF NOT EXISTS parts(
  id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER NOT NULL, assembly_id INTEGER,
  part_no TEXT UNIQUE NOT NULL,    -- 全局唯一：项目-总成-序号
  drawing_no TEXT, name TEXT NOT NULL, spec TEXT, material TEXT, thickness REAL,
  qty INTEGER NOT NULL DEFAULT 1, unit_weight REAL, category TEXT,
  route TEXT NOT NULL DEFAULT '[]', -- 工序路线 JSON 数组（工种代码，按先后）
  model_ref TEXT,                  -- 对应三维模型里的物体 id，多个用逗号分隔
  drawing_key TEXT, dxf_key TEXT, note TEXT, created INTEGER,
  dim_l INTEGER, dim_w INTEGER, dim_h INTEGER,  -- 单件成品外形尺寸 mm（长≥宽≥高），发货装车估算用
  blank_l INTEGER, blank_w INTEGER,             -- 板件下料(展开)尺寸 mm，激光排版用；没有就用 dim_l×dim_w
  parent_no TEXT,                  -- 上一级图纸的图号（这个零件列在哪张图的明细表里）
  kind TEXT                        -- part 自制件 | assembly 总成/部件(重量含子件，请购汇总时不重复算) | purchased 外购 | standard 标准件
);
CREATE INDEX IF NOT EXISTS ix_parts_asm ON parts(assembly_id);
CREATE TABLE IF NOT EXISTS tasks(
  id INTEGER PRIMARY KEY AUTOINCREMENT, part_id INTEGER NOT NULL, trade TEXT NOT NULL, seq INTEGER NOT NULL,
  qty_required INTEGER NOT NULL, qty_done INTEGER NOT NULL DEFAULT 0, price REAL,  -- price 非空=该零件该工序单独定价
  UNIQUE(part_id, trade)
);
CREATE INDEX IF NOT EXISTS ix_tasks_trade ON tasks(trade);
CREATE TABLE IF NOT EXISTS logs(
  id INTEGER PRIMARY KEY AUTOINCREMENT, task_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
  delta INTEGER NOT NULL, ts INTEGER NOT NULL, kind TEXT NOT NULL DEFAULT 'done', -- done | undo
  ref_id INTEGER, undone INTEGER NOT NULL DEFAULT 0, note TEXT,
  price REAL, price_type TEXT, unit_weight REAL,   -- 勾选当时的单价快照，月结算不受后改单价影响
  op_id TEXT UNIQUE                                -- 手机端重发保护
);
CREATE INDEX IF NOT EXISTS ix_logs_user_ts ON logs(user_id, ts);
CREATE INDEX IF NOT EXISTS ix_logs_ts ON logs(ts);

-- 文件（都存 R2，这里只记索引）kind: drawing 图纸 | dxf | laser_nc 激光代码 | laser_dxf | model 模型JSON | upload 原始上传 | out 其他输出
CREATE TABLE IF NOT EXISTS files(
  key TEXT PRIMARY KEY, kind TEXT NOT NULL, name TEXT, size INTEGER, job_id INTEGER, project_id INTEGER, part_id INTEGER, created INTEGER, meta TEXT
);

-- 后端任务队列：pdf 图纸转换 | feedback 一句话改错 | regen 重新生成
-- status: queued | running | done | failed | needs_a(转A处理)
CREATE TABLE IF NOT EXISTS jobs(
  id INTEGER PRIMARY KEY AUTOINCREMENT, type TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'queued',
  project_id INTEGER, created_by INTEGER, created INTEGER, updated INTEGER,
  node_id INTEGER, lease INTEGER, payload TEXT, result TEXT, msg TEXT, tries INTEGER NOT NULL DEFAULT 0, parent_id INTEGER
);
CREATE INDEX IF NOT EXISTS ix_jobs_status ON jobs(status);

-- 后端注册：管理员发一次性注册码 → 车间后端电脑用注册码换取自己的长期令牌，之后只"向外"连云端
CREATE TABLE IF NOT EXISTS node_codes(code_h TEXT PRIMARY KEY, expires INTEGER NOT NULL, used INTEGER NOT NULL DEFAULT 0, note TEXT);
CREATE TABLE IF NOT EXISTS nodes(
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, token_h TEXT UNIQUE, last_seen INTEGER, info TEXT, created INTEGER, revoked INTEGER NOT NULL DEFAULT 0
);

-- 给第三方 AI 的"培训教材"（A 远程维护，后端每次取最新）
CREATE TABLE IF NOT EXISTS playbooks(name TEXT PRIMARY KEY, text TEXT NOT NULL, updated INTEGER, by TEXT);

CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER, user_id INTEGER, action TEXT, detail TEXT);

INSERT OR IGNORE INTO settings(k,v) VALUES('strict_order','0'),('undo_hours','48'),('company','AI生产系统'),('loss_plate','10'),('loss_profile','5'),('loss_round','5'),('ship_km','1000'),('ship_handling','300'),('ship_rate_scale','1.0');
INSERT OR IGNORE INTO trades(code,name,seq,price,price_type,is_laser,outsourced) VALUES
 ('PURCH','到货验收',5,0,'piece',0,0),
 ('SAW','下料(锯切/气割)',10,0,'piece',0,0),
 ('LASER','激光切割',11,0,'piece',1,0),
 ('BEND','折弯',20,0,'piece',0,0),
 ('DRILL','钻孔',25,0,'piece',0,0),
 ('TURN','车削',26,0,'piece',0,0),
 ('WELD','焊接',30,0,'piece',0,0),
 ('GRIND','打磨',40,0,'piece',0,0),
 ('GALV','镀锌(外协)',50,0,'piece',0,1),
 ('PAINT','喷漆',55,0,'piece',0,0),
 ('ASSY','组装',60,0,'piece',0,0),
 ('QC','检验',90,0,'piece',0,0);
CREATE TABLE IF NOT EXISTS blobs(key TEXT NOT NULL, idx INTEGER NOT NULL, data BLOB, PRIMARY KEY(key,idx));
CREATE TABLE IF NOT EXISTS blob_meta(key TEXT PRIMARY KEY, size INTEGER, ctype TEXT);

-- 2026-12-07 工程师审图新增工序
INSERT OR IGNORE INTO trades(code,name,seq,price,price_type,is_laser,outsourced) VALUES
 ('PUNCH','数控转塔冲',15,0,'piece',0,0),('BEVEL','开坡口',22,0,'piece',0,0),('EXPAND','穿管胀管',42,0,'piece',0,0),('PREP','去漆打磨',56,0,'piece',0,0),
 ('WELD2','补焊(后焊件)',57,0,'piece',0,0),('GRIND2','补焊打磨',58,0,'piece',0,0),('PAINT2','补漆',59,0,'piece',0,0),('LEAK','气密性试验',43,0,'piece',0,0),('SEAL','打密封胶',61,0,'piece',0,0);

-- 2026-12-11 塔臂(臂架焊接件)工序：激光切管、攻丝、抛丸、焊后镗孔
INSERT OR IGNORE INTO trades(code,name,seq,price,price_type,is_laser,outsourced) VALUES
 ('TUBE','激光切管',12,0,'piece',1,0),('TAP','攻丝',27,0,'piece',0,0),('BLAST','抛丸',45,0,'piece',0,0),('BORE','焊后镗孔',47,0,'piece',0,0),('CLEAN','清洗/孔口防护',48,0,'piece',0,0);

-- 检验气泡表按图纸内容、件号、批次独立留存历史版本
CREATE TABLE IF NOT EXISTS inspection_sheets (
  code TEXT NOT NULL, part TEXT NOT NULL, file TEXT NOT NULL, digest TEXT NOT NULL,
  batch TEXT NOT NULL, revision INTEGER NOT NULL, updated INTEGER NOT NULL,
  editor INTEGER NOT NULL, sheet TEXT NOT NULL,
  PRIMARY KEY(code,part,file,digest,batch,revision)
);
