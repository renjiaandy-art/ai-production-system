// 在隔离数据库上验证：邮箱验证码通过后，开过账号的直接是自己的权限；伪造、过期、停用、管理员邮箱都不行
import { spawn } from 'node:child_process'
import { mkdtempSync, cpSync, mkdirSync, writeFileSync, rmSync, readFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import http from 'node:http'
import assert from 'node:assert/strict'
const root = resolve(process.env.RK_TEST_ROOT || '.'), wrangler = process.env.WRANGLER || join(root, 'node_modules/.bin/wrangler')
const dir = mkdtempSync(join(tmpdir(), 'rk-access-')), port = 19700 + process.pid % 300, kport = port + 300, team = 'http://127.0.0.1:' + kport
mkdirSync(join(dir, 'web')); cpSync(join(root, 'web/_worker.js'), join(dir, 'web/_worker.js')); writeFileSync(join(dir, 'web/index.html'), 'ok')
writeFileSync(join(dir, 'wrangler.toml'), 'name="t"\npages_build_output_dir="web"\ncompatibility_date="2026-05-01"\n[[d1_databases]]\nbinding="DB"\ndatabase_name="t"\ndatabase_id="local"\n')
const env = { ...process.env, WRANGLER_SEND_METRICS: 'false' }
const run = (a) => new Promise((ok, no) => { const c = spawn(wrangler, a, { cwd: dir, env }); let o = ''; c.stdout.on('data', d => o += d); c.stderr.on('data', d => o += d); c.on('close', r => r ? no(Error(o.slice(-600))) : ok(o)) })
const alg = { name: 'RSASSA-PKCS1-v1_5', modulusLength: 2048, publicExponent: new Uint8Array([1, 0, 1]), hash: 'SHA-256' }
const good = await crypto.subtle.generateKey(alg, true, ['sign', 'verify']), fake = await crypto.subtle.generateKey(alg, true, ['sign', 'verify'])
const jwk = { ...await crypto.subtle.exportKey('jwk', good.publicKey), kid: 'k1' }
const keys = http.createServer((q, r) => { r.setHeader('content-type', 'application/json'); r.end(JSON.stringify({ keys: [jwk] })) }).listen(kport, '127.0.0.1')
const b = (x) => Buffer.from(x).toString('base64url'), T = Math.floor(Date.now() / 1000)
const jwt = async (email, o = {}, key = good) => { const m = b(JSON.stringify({ alg: 'RS256', kid: 'k1' })) + '.' + b(JSON.stringify({ iss: team, aud: ['app'], exp: T + 600, email, ...o })); return { 'cf-access-jwt-assertion': m + '.' + b(new Uint8Array(await crypto.subtle.sign('RSASSA-PKCS1-v1_5', key.privateKey, Buffer.from(m)))) } }
const user = (n, role, active = 1) => `INSERT INTO users(username,name,role,trades,pw,must_change,active,created) VALUES('${n}','${n.split('@')[0]}','${role}','[]','x',0,${active},0);\n`
writeFileSync(join(dir, 'seed.sql'), readFileSync(join(root, 'schema.sql'), 'utf8') + '\n' + user('tech@a.com', 'tech') + user('gone@a.com', 'tech', 0) + user('boss@a.com', 'admin') + user('chief', 'admin') + user('old', 'admin', 0) + `INSERT INTO settings(k,v) VALUES('access_team','${team}'),('access_aud','app'),('access_admins','Owner@A.com=chief, left@a.com=old，bad@a.com, ghost@a.com=nobody');\n`)
const call = (path, headers = {}, method = 'GET') => new Promise((ok, no) => { const r = http.request({ host: '127.0.0.1', port, path, method, headers: { 'content-type': 'application/json', ...headers } }, s => { let t = ''; s.on('data', d => t += d); s.on('end', () => ok({ status: s.statusCode, body: t })) }); r.on('error', no); if (method === 'POST') r.write('{}'); r.end() })
const me = async (h) => JSON.parse((await call('/api/me', h)).body).user
let srv
try {
  await run(['d1', 'execute', 't', '--local', '--file', 'seed.sql', '--persist-to', 'state', '-y'])
  srv = spawn(wrangler, ['pages', 'dev', 'web', '--ip', '127.0.0.1', '--port', String(port), '--persist-to', 'state'], { cwd: dir, env, detached: true, stdio: 'ignore' })
  for (let i = 0; i < 80; i++) { try { if ((await call('/api/ping')).status === 200) break } catch {} await new Promise(r => setTimeout(r, 250)) }
  const t = await me(await jwt('Tech@A.com')); assert.deepEqual([t.role, t.access, t.sso, t.email], ['tech', true, false, 'tech@a.com']); assert.ok(t.id > 0 && t.perms.includes('issues') && !t.perms.includes('users'))
  assert.equal((await call('/api/users', await jwt('tech@a.com'))).status, 403)                       // 技术员不能管账号
  const other = await me(await jwt('new@a.com')); assert.deepEqual([other.id, other.role, other.sso], [0, 'screen', true])      // 没开账号的仍是只看和回复
  for (const h of [{}, await jwt('tech@a.com', {}, fake), await jwt('tech@a.com', { exp: T - 5 }), await jwt('tech@a.com', { aud: ['x'] }), await jwt('tech@a.com', { iss: 'http://x' }), await jwt('gone@a.com'), { 'cf-access-authenticated-user-email': 'tech@a.com' }]) assert.equal((await me(h)).username, 'lan')
  const boss = await me(await jwt('boss@a.com')); assert.deepEqual([boss.id, boss.role], [0, 'screen'])      // 管理员邮箱仍要输密码
  const own = await me(await jwt('owner@a.com')); assert.deepEqual([own.username, own.role, own.access, own.email], ['chief', 'admin', true, 'owner@a.com'])      // 点名的邮箱直接是管理员
  assert.equal((await call('/api/users', await jwt('owner@a.com'))).status, 200)
  for (const m of ['bad@a.com', 'ghost@a.com', 'chief', 'chief@a.com', 'owner@a.com.cn']) assert.deepEqual([(await me(await jwt(m))).id, (await me(await jwt(m))).role], [0, 'screen'])   // 没点名、写错、像账号名的都不行
  assert.equal((await me(await jwt('left@a.com'))).username, 'lan')                                    // 绑定的账号停用了
  assert.equal((await me(await jwt('owner@a.com', {}, fake))).username, 'lan')
  assert.equal(JSON.parse((await call('/api/settings', { ...await jwt('owner@a.com'), 'sec-fetch-site': 'cross-site' }, 'POST')).body).error, '请在生产系统页面里操作')
  assert.equal((await call('/api/settings', await jwt('tech@a.com'), 'POST')).status, 403)             // 技术员改不了这个名单
  const p = '/api/import'
  assert.equal(JSON.parse((await call(p, { ...await jwt('tech@a.com'), 'sec-fetch-site': 'cross-site' }, 'POST')).body).error, '请在生产系统页面里操作')
  assert.notEqual(JSON.parse((await call(p, { ...await jwt('tech@a.com'), 'sec-fetch-site': 'same-origin' }, 'POST')).body).error, '请在生产系统页面里操作')
  console.log('access login ok')
} finally { keys.close(); if (srv) try { process.kill(-srv.pid) } catch {} rmSync(dir, { recursive: true, force: true }) }
