import { request } from '../api/client.js'
import { readEvents } from './events.js'

// 服务端每 10 秒发心跳。等不到首帧或连续错过心跳时只结束读取，由页面查询原请求回执。
export async function streamTurn(body, signal, callback) {
  const connection = new AbortController()
  let timer
  const renew = () => {
    clearTimeout(timer)
    timer = setTimeout(() => connection.abort(), 45000)
  }
  const stop = () => connection.abort()
  signal.addEventListener('abort', stop, { once: true })
  try {
    signal.throwIfAborted()
    renew()
    const response = await request('/chat/stream', {
      method: 'POST',
      body,
      stream: true,
      signal: connection.signal,
    })
    await readEvents(response.body, callback, renew)
  } finally {
    clearTimeout(timer)
    signal.removeEventListener('abort', stop)
  }
}
