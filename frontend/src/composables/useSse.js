import { request } from '../api/client.js'

import { readEvents } from './events.js'
export async function streamTurn(body, signal, callback) {
  const response = await request('/chat/stream', { method: 'POST', body, stream: true, signal })
  await readEvents(response.body, callback)
}
