// 在隔离数据库上验证：伪造 Host 或来源 IP 得不到管理员，登录码一次有效
import { spawn } from 'node:child_process'
import { mkdtempSync, cpSync, mkdirSync, writeFileSync, rmSync, readFileSync, symlinkSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { createHash, randomBytes } from 'node:crypto'
import http from 'node:http'
import assert from 'node:assert/strict'
const root = resolve(process.env.RK_TEST_ROOT || '.'), wrangler = process.env.WRANGLER || join(root, 'node_modules/.bin/wrangler')
const dir = mkdtempSync(join(tmpdir(), 'rk-login-')), port = 18800 + process.pid % 900, tok = 'test-token-' + process.pid
mkdirSync(join(dir, 'web')); cpSync(join(root, 'web/_worker.js'), join(dir, 'web/_worker.js')); writeFileSync(join(dir, 'web/index.html'), 'ok')
writeFileSync(join(dir, 'wrangler.toml'), 'name="t"\npages_build_output_dir="web"\ncompatibility_date="2026-05-01"\n[[d1_databases]]\nbinding="DB"\ndatabase_name="t"\ndatabase_id="local"\n')
const env = { ...process.env, WRANGLER_SEND_METRICS: 'false' }
const run = (a) => new Promise((ok, no) => { const c = spawn(wrangler, a, { cwd: dir, env }); let o = ''; c.stdout.on('data', d => o += d); c.stderr.on('data', d => o += d); c.on('close', r => r ? no(Error(o.slice(-600))) : ok(o)) })
const digest = text => createHash('sha256').update(text).digest('hex')
const secret = randomBytes(32).toString('hex'), h = digest(tok), workshop = randomBytes(32).toString('hex')
const proof = digest(h + ':' + secret + ':2')
const execSql = sql => run(['d1', 'execute', 't', '--local', '--command', sql, '--persist-to', 'state', '-y'])
writeFileSync(join(dir, 'seed.sql'), readFileSync(join(root, 'schema.sql'), 'utf8') + `\nINSERT INTO users(username,name,role,trades,pw,must_change,active,created) VALUES('boss','管理员','admin','[]','x',0,1,0);\nINSERT INTO nodes(name,token_h,created) VALUES('t','${h}',0),('workshop','${digest(workshop)}',0);
INSERT INTO users(username,name,role,trades,pw,must_change,active,created) VALUES('launcher','指定账号','admin','[]','x',0,1,0);\n`)
const get = (path, headers = {}, method = 'GET') => new Promise((ok, no) => { const r = http.request({ host: '127.0.0.1', port, path, method, headers }, s => { let b = ''; s.on('data', d => b += d); s.on('end', () => ok({ status: s.statusCode, headers: s.headers, body: b })) }); r.on('error', no); if (method === 'POST') r.write('{}'); r.end() })
let srv
try {
  await run(['d1', 'execute', 't', '--local', '--file', 'seed.sql', '--persist-to', 'state', '-y'])
  srv = spawn(wrangler, ['pages', 'dev', 'web', '--ip', '127.0.0.1', '--binding', 'LOCAL_LAUNCHER_HASH='+proof, '--binding', 'LOCAL_ADMIN_ID=2', '--port', String(port), '--persist-to', 'state'], { cwd: dir, env, detached: true, stdio: 'ignore' })
  for (let i = 0; i < 80; i++) { try { if ((await get('/api/ping')).status === 200) break } catch {} await new Promise(r => setTimeout(r, 250)) }
  const role = async (x) => JSON.parse((await get('/api/me', x)).body).user.role
  assert.equal(await role({}), 'screen')
  for (const x of [{ Host: '127.0.0.1' }, { Host: 'localhost' }, { Host: '127.0.0.1', 'CF-Connecting-IP': '127.0.0.1', 'X-Forwarded-For': '127.0.0.1' }]) { assert.equal(await role(x), 'screen'); assert.notEqual((await get('/api/users', x)).status, 200) }
  assert.equal((await get('/api/node/local-code', {}, 'POST')).status, 401)
  assert.equal((await get('/api/local?c=bad')).status, 401)
  const issue = (token, key) => get('/api/node/local-code', {Authorization:'Bearer '+token, 'X-Launcher-Secret': key, 'X-Forwarded-For':'127.0.0.1'}, 'POST')
  for (const [token, key] of [[workshop,''],[workshop,secret],[tok,''],[tok,randomBytes(32).toString('hex')]])
    assert.equal((await issue(token,key)).status,403)
  async function ticket() {
    const result = await issue(tok,secret)
    assert.equal(result.status,200)
    return JSON.parse(result.body).code
  }
  const code = await ticket()
  const a = await get('/api/local?c=' + code); assert.equal(a.status, 302); const cookie = a.headers['set-cookie'][0].split(';')[0]
  assert.equal(await role({ cookie }), 'admin'); assert.equal((await get('/api/users', { cookie })).status, 200)
  assert.equal((await get('/api/local?c=' + code)).status, 401)
  assert.equal(JSON.parse((await get('/api/me',{cookie})).body).user.id,2)
  const again = await ticket()
  assert.equal(Object.hasOwn(JSON.parse((await get('/api/settings',{cookie})).body).settings,'local_code'),false)
  const races = await Promise.all([get('/api/local?c='+again),get('/api/local?c='+again)])
  assert.deepEqual(races.map(x=>x.status).sort(),[302,401])
  const expired = await ticket()
  await execSql("UPDATE settings SET v=substr(v,1,65)||'1'||substr(v,76) WHERE k='local_code'")
  assert.equal((await get('/api/local?c='+expired)).status,401)
  const revoked = await ticket()
  await execSql('UPDATE nodes SET revoked=1 WHERE id=1')
  assert.equal((await get('/api/local?c='+revoked)).status,403)
  assert.equal((await issue(tok,secret)).status,401)
  console.log('local login ok')
} finally { if (srv) try { process.kill(-srv.pid) } catch {} rmSync(dir, { recursive: true, force: true }) }
