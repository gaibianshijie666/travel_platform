// 每天一张 A4。用本机字体在画布排版中文，避开在线字体、瓦片跨域和未加载的异步地图。
const W = 1240,
  H = 1754
const pine = '#105951',
  ink = '#162e3b',
  muted = '#50686d',
  orange = '#b15420'
function page(plan, day, index) {
  const canvas = document.createElement('canvas')
  canvas.width = W
  canvas.height = H
  const c = canvas.getContext('2d')
  function box(x, y, w, h, color) {
    c.fillStyle = color
    c.fillRect(x, y, w, h)
  }
  function label(text, x, y, size, color = ink, heavy = false, max = 1080) {
    c.font =
      (heavy ? 'bold ' : '') + size + 'px "Microsoft YaHei", "PingFang SC", "Noto Sans CJK SC", sans-serif'
    c.fillStyle = color
    c.fillText(String(text), x, y, max)
  }
  function paragraph(text, x, y, width, size, color) {
    let line = ''
    for (const char of text) {
      if (c.measureText(line + char).width > width && line) {
        label(line, x, y, size, color)
        line = ''
        y += size + 10
      }
      line += char
    }
    label(line, x, y, size, color)
  }
  const p = plan.preferences
  box(0, 0, W, H, 'white')
  box(0, 0, W, 226, pine)
  label('行屿旅行    /    我的行程', 74, 71, 28, 'white')
  label(p.city + ' · 第 ' + (index + 1) + ' 天', 72, 159, 62, 'white', true)
  label(day.date, 900, 77, 32, 'white')
  label(p.people + ' 人同行  ·  ' + p.pace + '节奏', 900, 149, 28, 'white', false, 270)
  label('今日路线', 75, 297, 34, pine, true)
  label('活动、餐饮与市内交通预估  ¥' + day.cost, 640, 297, 28, muted, false, 520)
  box(74, 329, 1092, 332, '#eef6f2')
  const y = day.stops.map((stop) => stop.lat)
  // 按首站纬度缩放经度，保留方位与长宽比。
  const scaleX = Math.cos((day.stops[0].lat * Math.PI) / 180)
  const xs = day.stops.map((stop) => stop.lon * scaleX)
  const mid = (a) => (Math.max(...a) + Math.min(...a)) / 2
  const range = (a) => Math.max(...a) - Math.min(...a)
  const scale = Math.min(580 / Math.max(0.00001, range(xs)), 198 / Math.max(0.00001, range(y)))
  const xy = xs.map((v, i) => [440 + (v - mid(xs)) * scale, 486 - (y[i] - mid(y)) * scale])
  // 相邻入口在全程缩放下可能重合，给序号留出彼此独立的圆形区域。
  for (let i = 1; i < xy.length; i++) {
    const [u, v] = xy[i]
    const clear = (x, y) => xy.slice(0, i).every(([a, b]) => Math.hypot(x - a, y - b) >= 60)
    if (clear(u, v)) continue
    for (let angle = 0; angle < 2 * Math.PI; angle += Math.PI / 8) {
      const x = u + 68 * Math.cos(angle),
        y = v + 68 * Math.sin(angle)
      if (x >= 150 && x <= 740 && y >= 383 && y <= 605 && clear(x, y)) {
        xy[i] = [x, y]
        break
      }
    }
  }
  c.beginPath()
  xy.forEach(([u, v], i) => {
    if (i) c.lineTo(u, v)
    else c.moveTo(u, v)
  })
  c.strokeStyle = pine
  c.lineWidth = 5
  c.setLineDash([13, 9])
  c.stroke()
  c.setLineDash([])
  xy.forEach(([u, v], i) => {
    c.beginPath()
    c.arc(u, v, 24, 0, 2 * Math.PI)
    c.fillStyle = i === 0 ? orange : pine
    c.fill()
    label(i + 1, u - 8, v + 10, 28, 'white', true)
  })
  label('北 ↑', 106, 387, 24, pine, true)
  label('顺序示意 · 非导航', 830, 431, 27, pine, true)
  label('直线合计 ' + day.distance + ' km', 830, 488, 26, muted)
  label(day.stops.length + ' 个地点', 830, 542, 26, muted)
  day.stops.forEach((stop, i) => {
    const top = 746 + i * 236
    label('0' + (i + 1), 80, top, 34, orange, true)
    label(stop.name, 171, top, 36, ink, true, 655)
    label(stop.arrival + ' – ' + stop.leave, 872, top, 30, pine, true)
    label(stop.idea + '。', 171, top + 53, 28, ink, false, 974)
    label(stop.tip + '。', 171, top + 99, 25, muted, false, 975)
    const transit = stop.transfer ? '  ·  转场 ' + stop.transfer + ' 分钟' : ''
    const rest = stop.break_minutes ? '  ·  午休 ' + stop.break_minutes + ' 分钟' : ''
    label(
      '游览 ' + stop.minutes + ' 分钟  ·  活动 ¥' + stop.cost + '/人' + transit + rest,
      171,
      top + 149,
      24,
      pine,
    )
    box(76, top + 186, 1088, 2, '#dfe9e8')
  })
  label('全程估算  ¥' + plan.cost, 76, 1487, 31, pine, true)
  label(
    '活动 ¥' + plan.activity + '    餐饮 ¥' + plan.meals + '    市内交通 ¥' + plan.transit,
    490,
    1487,
    25,
    ink,
    false,
    657,
  )
  label('行前提醒', 76, 1551, 24, muted)
  paragraph(plan.disclaimer, 76, 1590, 1060, 24, muted)
  label('行屿旅行', 76, 1702, 23, pine, true)
  label(index + 1 + ' / ' + plan.days.length, 1068, 1702, 23, muted)
  return new Promise((resolve, reject) =>
    canvas.toBlob(
      (blob) => (blob ? resolve(blob) : reject(new Error('浏览器无法生成页面图像'))),
      'image/jpeg',
      0.93,
    ),
  )
}

// 仅将本地渲染完成的 JPEG 写入 PDF，无脚本、外链或用户输入的原始 PDF 指令。
export async function tripPdf(plan) {
  const chunks = [],
    offsets = [0]
  let length = 0
  const put = (v) => {
    chunks.push(v)
    length += typeof v === 'string' ? v.length : v.size
  }
  function object(n, head, image) {
    offsets[n] = length
    put(n + ' 0 obj\n' + head)
    if (image) {
      put('\nstream\n')
      put(image)
      put('\nendstream')
    }
    put('\nendobj\n')
  }
  put('%PDF-1.4\n')
  object(1, '<< /Type /Catalog /Pages 2 0 R >>')
  object(
    2,
    '<< /Type /Pages /Count ' +
      plan.days.length +
      ' /Kids [' +
      plan.days.map((_, i) => 3 + i * 3 + ' 0 R').join(' ') +
      '] >>',
  )
  for (const [i, d] of plan.days.entries()) {
    const jpeg = await page(plan, d, i),
      n = 3 + i * 3
    object(
      n,
      '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /XObject << /Im ' +
        (n + 1) +
        ' 0 R >> >> /Contents ' +
        (n + 2) +
        ' 0 R >>',
    )
    object(
      n + 1,
      '<< /Type /XObject /Subtype /Image /Width ' +
        W +
        ' /Height ' +
        H +
        ' /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length ' +
        jpeg.size +
        ' >>',
      jpeg,
    )
    const draw = 'q 595 0 0 842 0 0 cm /Im Do Q'
    object(n + 2, '<< /Length ' + draw.length + ' >>\nstream\n' + draw + '\nendstream')
  }
  const xref = length
  put('xref\n0 ' + offsets.length + '\n0000000000 65535 f \n')
  for (const pos of offsets.slice(1)) put(String(pos).padStart(10, '0') + ' 00000 n \n')
  put('trailer\n<< /Size ' + offsets.length + ' /Root 1 0 R >>\nstartxref\n' + xref + '\n%%EOF\n')
  return new Blob(chunks, { type: 'application/pdf' })
}
