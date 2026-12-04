"""AG 内部 agent 岗位定义（工作流的"人事表"）。
原则（见 docs/AG_工作流设计.md）：
  1. 能用脚本的全部用脚本（解析 BOM、DWG 转换、尺寸链、建模、出图、干涉检查、报价算账），模型只做脚本判不了的事；
  2. 每个岗位按能力挑模型：看图的必须是视觉模型，读表/算账的不用视觉模型；
  3. 做的和查的不能是同一个模型（质检员要和建模员不同模型、最好不同厂家）；
  4. 复核不通过不入库：脚本规则校验 → 质检员复核 → 才能导入；
  5. 每次出错、人工修正都记进知识库，下次自动喂给对应岗位（良性迭代）。
need: 必须具备的能力；want: 加分能力及权重；cost: 对费用的敏感度(0~1，越高越挑便宜/快的)；kb: 默认喂的知识库文件"""

ROLES = [
    {'id': 'dispatcher', 'name': '调度员', 'desc': '理解指令、拆任务、派活、汇总进度；聊天框背后的总管',
     'need': ['text'], 'want': {'reason': 2, 'quality': 3, 'zh': 1}, 'cost': 0.3, 'kb': ['AG工作手册.md']},
    {'id': 'reader', 'name': '识图员', 'desc': '看原图：认视图/标题栏/参数表/剖视，理解图纸自定的画法规律，输出结构化读图结果',
     'need': ['vision'], 'want': {'quality': 3, 'reason': 1}, 'cost': 0.2, 'kb': ['人类读图要领.md', '建模与工艺知识库.md']},
    {'id': 'table', 'name': '读表员', 'desc': '读 BOM/Excel/花名册/报价模板的表头和含义（只读文字，不用视觉模型）',
     'need': ['text'], 'avoid': ['vision_only'], 'want': {'fast': 2, 'zh': 1}, 'cost': 0.8, 'kb': []},
    {'id': 'process', 'name': '工艺员', 'desc': '规则判不了的工艺路线、材料、下料方式；给出依据',
     'need': ['text'], 'want': {'quality': 2, 'zh': 1}, 'cost': 0.6, 'kb': ['建模与工艺知识库.md']},
    {'id': 'modeler', 'name': '建模员', 'desc': '脚本建不出来的零件：按零件族写参数（不是凭空想象），交脚本生成实体',
     'need': ['text'], 'want': {'code': 2, 'reason': 2, 'quality': 2}, 'cost': 0.3, 'kb': ['建模与工艺知识库.md', 'BRIEF_PART.md', '犯错分析.md']},
    {'id': 'assembler', 'name': '装配员', 'desc': '按图摆总成：套图、找特征点、力学常理、对称、互换旋转偏移试干涉',
     'need': ['text'], 'want': {'reason': 3, 'vision': 1, 'quality': 2}, 'cost': 0.2, 'kb': ['装配总成打法.md', 'BRIEF_ASM.md', '人类读图要领.md']},
    {'id': 'reviewer', 'name': '质检员', 'desc': '复核：拿生成的三视图/尺寸/重量和原图对比，不通过退回并写明原因；必须和建模员不是同一个模型',
     'need': ['text'], 'want': {'vision': 2, 'reason': 2, 'quality': 2}, 'cost': 0.3, 'kb': ['犯错分析.md', '建模与工艺知识库.md'], 'differ_from': ['modeler', 'assembler']},
    {'id': 'quoter', 'name': '报价员', 'desc': '报价：算账全由脚本完成，模型只负责对照公司模板的表头',
     'need': ['text'], 'want': {'fast': 2}, 'cost': 0.9, 'kb': []},
    {'id': 'assistant', 'name': '助手', 'desc': '回答系统使用问题、查数据；超出本系统范围的事一律不做',
     'need': ['text'], 'want': {'fast': 2, 'zh': 2, 'quality': 1}, 'cost': 0.7, 'kb': ['AG工作手册.md']},
    {'id': 'curator', 'name': '知识员', 'desc': '把出错记录、人工修正整理成知识库条目（问题/原因/做法/验证），去重合并，定时备份',
     'need': ['text'], 'want': {'quality': 2, 'zh': 1}, 'cost': 0.6, 'kb': ['犯错分析.md']},
]
ROLE = {r['id']: r for r in ROLES}

# 流水线：每一步是谁干（script=脚本，不花 token）
PIPELINE = [
    ('解压/认资料', 'script'), ('BOM 解析', 'script'), ('零件清单+初排工艺', 'script'), ('DWG 转换', 'script'),
    ('原图出 PDF', 'script'), ('读图（脚本读不懂的图纸）', 'reader'), ('零件建模（规则族）', 'script'),
    ('零件补建（规则族判不了的）', 'modeler'), ('零件复核：脚本校验', 'script'), ('零件复核：质检员', 'reviewer'),
    ('总成装配', 'script'), ('装配补正（干涉/套图不过的）', 'assembler'), ('装配复核', 'reviewer'),
    ('生产图纸+工艺卡', 'script'), ('问题清单+解决方案', 'reviewer'), ('导入系统', 'script'), ('经验入库', 'curator'),
]
