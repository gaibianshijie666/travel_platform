import assert from 'node:assert/strict'
import { test } from 'node:test'
import { readEvents } from '../src/composables/events.js'

function input(text, size) {
  const bytes = new TextEncoder().encode(text)
  return new ReadableStream({
    start(controller) {
      for (let i = 0; i < bytes.length; i += size) controller.enqueue(bytes.slice(i, i + size))
      controller.close()
    },
  })
}
test('UTF-8 被截在任意字节仍可还原中文，多帧合并与心跳都能处理', async () => {
  const signal =
    ': ping\r\n\r\nevent: token\r\ndata: {"delta":"洱海🌅"}\r\n\r\nevent: done\ndata: {"id":1}\n\n'
  for (const size of [1, 2, 3, 7, 35, 1024]) {
    const got = []
    await readEvents(input(signal, size), (name, data) => got.push([name, data]))
    assert.deepEqual(got, [
      ['token', { delta: '洱海🌅' }],
      ['done', { id: 1 }],
    ])
  }
})
test('没有 done 事件必须提示恢复，不把半段内容当成完成', async () => {
  await assert.rejects(
    readEvents(input('event: token\ndata: {"delta":"半段"}\n\n', 4), () => {}),
    /传输中断/,
  )
})

test('SSE 心跳也应重置断流计时器', async () => {
  let bytes = 0
  const stream = new ReadableStream({
    start(ctrl) {
      const enc = new TextEncoder()
      ctrl.enqueue(enc.encode(': ping\n\n'))
      ctrl.enqueue(enc.encode('event: done\ndata: {}\n\n'))
      ctrl.close()
    },
  })
  await readEvents(
    stream,
    () => {},
    () => bytes++,
  )
  assert.equal(bytes, 2)
})
