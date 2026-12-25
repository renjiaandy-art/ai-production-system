# AI生产系统

面向钣金/焊接加工厂的 AI 生产管理系统：从客户图纸和 BOM 出发，自动生成有层级 BOM、零件清单与工艺路线、下料图清单、三维模型、材料请购和车间进度，并按工厂设备能力检查零件能不能做。

> English: [README.md](README.md)
>
> 本仓库含代码和通用知识库。客户图纸、BOM、设备台账等资料不在仓库里（见 `.gitignore`）。

## 功能
- **总装·BOM**：客户 BOM 树 → 总成 / 部件 / 零件，原图、生产图纸、工艺卡按 BOM 序号对应
- **三维**：整机与部件三维查看（爆炸、分层、导出 STEP/IGES）
- **加工分类 / 材料请购 / 库存管理**
- **加工设备**：设备台账导入、能力参数（激光功率与台面、折弯吨位与长度…），自动检查零件是否超出本厂能力
- **问题清单 / 生产进度 / 车间大屏 / 手机端报工**
- **运输**：勾选项目 → 自动排车(设备直立、地板排布可转向、核载重和 4 米限高)，选总运费最低的车型或混合车队，输入公里数估运费(运价可改)，三维装车/发车动画
- **AG 助手**：对接国内外大模型（API Key 本机加密保存）
- **没有物料清单也能导入**：客户只给图纸时，用视觉模型读图、拆件、定位，尺寸由脚本按原图线条核对（`pipe/ai_import.py`）
- **三维和原图自动对照**：把三维里每件投影叠到客户总图上，绿线对上、红线摆偏。同一种扣件有朝上也有朝下的会提醒装反，没改对也没写原因的不能上线（`pipe/asm_check.py`）
- **本厂默认做法拦截**：说过的工艺要求写成规则，不符合就不能上线（`pipe/shop_rules.py`）
- **问题直接回复**：工程师在每条问题下打字或说话回复，AI 帮着问清楚，提交后每晚统一修改，谁答的有记录
- **项目分类和登录**：按产品和状态找项目。可接 Cloudflare Access 邮箱验证码，开过账号的邮箱进来就是自己的权限
- **黑湖小工单对接（开发中）**：导出黑湖「有层级」BOM 导入表

## Teamcenter PL 清单项目导入
`pipe/sx_import.py <资料目录>`：读 Teamcenter 导出的 `*-PL-*.xls`，按工厂人工拆图规则生成：
- 有层级 BOM（钢板 S235JR→Q235B，下料尺寸取 Raw Measure）
- 每块钢板一张下料图，命名 `平板型式 - <图号>A-<版本>-<序号> Q235B,<件数>件,t<板厚>.DXF`
  （版本取图纸 PDF 版本；部件没有自己的图时用「Represented By」里代表它的图号；单板部件不带序号）
- 黑湖 BOM 导入表 `<图号>_黑湖BOM_有层级.xlsx`、钢板清单 `plates.json`

## 运行（macOS / Linux）
```bash
# Node 20 + wrangler 4（Cloudflare Pages 本地模式，数据库为本地 D1/SQLite）
npm i wrangler@4.86.0
# Python 3.9+：cadquery 2.4、ezdxf、PyMuPDF、xlrd、openpyxl、shapely、numpy<2
# 中文字体：自备黑体放到 pipe/simhei.ttf（字体不随代码分发）
./start.sh            # 打开 http://127.0.0.1:8789/ （未配置本机启动器时使用账号密码登录）
```
如需本机自动登录，单独配置仅运行用户可读的 launcher.cred（权限 0600）。JSON 字段 admin_id 指定在用的管理员账号，secret 为独立随机的 32 字节小写十六进制串。启动器结合本机已有节点凭据申请一次性码。普通车间节点无权申请。凭据文件不入库。

服务：8789 网页与 API，8791 CAD 导出服务（cad_srv.py），8792 AG 助手（ag/agsrv.py）。

## 目录
- `web/` 前端（原生 JS）与 `_worker.js` 后端（Pages Functions + D1）
- `pipe/` 资料导入、BOM 解析、工艺、三维、出图
- `ag/` AG 助手服务
- `schema.sql` 数据库结构
- `docs/本厂专用规则.md` 客户代号和专用特例怎样留在本机，不进公开代码
- `tests/` 自动测试

## 知识库
`knowledge/`：所有经验、规则和工程师核对结果。智能体工作前先读 `knowledge/AGENT_GUIDE.md`。人可以先看这几篇：
- [老师傅怎么看图](knowledge/craft-reading-drawings.md)
- [总成怎么装](knowledge/craft-assembly.md)
- [按加工方式建模](knowledge/craft-modeling.md)
- [犯过的错](knowledge/review/mistakes.md)
- [本厂默认做法](knowledge/shop-defaults.md)和 [20 类产品专题](knowledge/products/README.md)

## 提意见
看到不对的、你们厂做法不一样的，欢迎到 Issues 里说。写清三点就行：哪里不对、你们怎么做、为什么。**不要贴客户图纸、图号和公司名称。**核实后会写进知识库。

## 邮箱登录（可选）
系统设置里填三项：`access_team`（Cloudflare Access 团队网址）、`access_aud`（应用标识）、`site_url`（带验证的外网入口）。管理员要用邮箱直接进，再填 `access_admins`，写法是 邮箱=管理员账号，没点名的管理员仍要输密码。不填就只用账号密码登录。

## 许可证

本仓库自有代码采用 MIT（见 `LICENSE`）。随附的第三方文件保留各自许可证。`web/rk2/viewer/` 的 DWG 预览含 GPL-3.0 的 LibreDWG 组件，连同它一起分发时须遵守 GPL，详见 `web/rk2/viewer/THIRD-PARTY.txt`。
