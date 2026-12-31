// 保留不完整 UTF-8 字符和跨包分隔符，一次网络读取可以包含多帧。
export async function readEvents(stream, callback, onChunk) {
  const reader = stream.getReader()
  const decoder = new TextDecoder()
  let text = '',
    seenEnd = false
  try {
    while (true) {
      const { done, value } = await reader.read()
      if (!done) onChunk?.()
      text += decoder.decode(value, { stream: !done })
      const frames = text.split(/\r?\n\r?\n/)
      text = frames.pop()
      for (const frame of frames) {
        if (!frame.trim() || frame.startsWith(':')) continue
        const lines = frame.split(/\r?\n/)
        const name = lines
          .find((s) => s.startsWith('event:'))
          ?.slice(6)
          .trim()
        const raw = lines
          .filter((s) => s.startsWith('data:'))
          .map((s) => s.slice(5).trimStart())
          .join('\n')
        if (!name || !raw) continue
        callback(name, JSON.parse(raw))
        if (name === 'done') seenEnd = true
      }
      if (done) break
    }
  } finally {
    reader.releaseLock()
  }
  if (!seenEnd) throw new Error('回复传输中断，请从历史会话查看。')
}
