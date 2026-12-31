import assert from 'node:assert/strict'
import test from 'node:test'
import {
  tokenReader,
  canConfirm,
  defaults,
  favorite,
  normalizeHost,
  query,
  requestId,
  sessionFrames,
  shift,
} from '../src/lib/model.js'
test('本地与 HTTPS 接口地址；不接受明文公网、路径和凭据', () => {
  assert.equal(normalizeHost('HTTPS://Travel.Example.org/api/'), 'https://travel.example.org')
  assert.equal(normalizeHost('http://192.168.1.8:8835'), 'http://192.168.1.8:8835')
  for (const url of [
    'http://example.org',
    'http://192.168.1.500',
    'https://host/a',
    'https://u:p@x',
    'https://example.org#other',
    'https://example.org:99999',
  ])
    assert.throws(() => normalizeHost(url))
})
test('只允许明确演示模式办理', () => {
  assert.equal(canConfirm({ payment_mode: 'demo' }), true)
  for (const v of [null, {}, { payment_mode: 'live' }]) assert.equal(canConfirm(v), false)
})
test('偏好与收藏不传备注或客户端价格', () => {
  const p = {
    city: '大理',
    days: '1',
    people: '2',
    budget: '',
    start: '2027-01-01',
    pace: '标准',
    interests: ['自然'],
    notes: '备注',
  }
  const out = favorite({ preferences: p, cost: 5, days: [{ stops: [{ name: '古城', cost: 5 }] }] })
  assert.deepEqual(out.route, [['古城']])
  assert.equal(out.preferences.budget, null)
  assert.equal(out.preferences.people, 2)
  assert.ok(!('notes' in out.preferences))
  assert.ok(!('start' in defaults(p)))
})
test('跨年日期与搜索条件', () => {
  assert.equal(shift('2026-12-31', 1), '2027-01-01')
  assert.equal(query('hotels', { q: 'a&b', x: '', free_cancel: false }), 'hotels?q=a%26b&free_cancel=false')
})
test('对话回执识别与请求去重编号', () => {
  assert.equal(sessionFrames('event: done\r\ndata: {"status":"completed"}\r\n\r\n').status, 'completed')
  assert.equal(sessionFrames('event: token\ndata: {"delta":"好"}\n\n'), undefined)
  assert.match(requestId(), /^[A-Za-z0-9_-]{8,64}$/)
  assert.equal(new Set(Array.from({ length: 100 }, requestId)).size, 100)
})

test('微信流式消息的逐字节分段、中文与替换帧', () => {
  const frames = []
  const read = tokenReader((value) => frames.push(value))
  const stream =
    ': ping\r\n\r\nevent: token\ndata: {"delta":"云"}\n\nevent: token\ndata: {"delta":"南"}\n\nevent: replace\ndata: {"answer":"大理"}\n\n'
  for (const byte of new TextEncoder().encode(stream)) read(Uint8Array.of(byte).buffer)
  assert.deepEqual(frames, ['云', '云南', '大理'])
})
