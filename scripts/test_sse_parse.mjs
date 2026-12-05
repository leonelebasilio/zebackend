/** Simula o parser SSE do frontend (sem auth). */
const sample = [
  'event: session\ndata: {"session_id":"abc"}\n\n',
  'event: token\ndata: {"text":"Pensando…"}\n\n',
  'event: token\ndata: {"text":"Certo, vou consultar."}\n\n',
  'event: tool_result\ndata: {"tool":"listar_pedidos","ok":true,"data":[{"numero":939,"status":"aberto"}]}\n\n',
  'event: done\ndata: {"session_id":"abc"}', // sem \\n\\n final — bug antigo
].join('')

function* parse(buffer) {
  const normalized = buffer.replace(/\r\n/g, '\n')
  for (const block of normalized.split('\n\n')) {
    const trimmed = block.trim()
    if (!trimmed) continue
    let event = 'message'
    let dataRaw = ''
    for (const line of trimmed.split('\n')) {
      if (line.startsWith('event:')) event = line.slice(6).trim()
      if (line.startsWith('data:')) dataRaw += line.slice(5).trim()
    }
    if (!dataRaw) continue
    yield { event, data: JSON.parse(dataRaw) }
  }
}

const events = [...parse(sample)]
console.log('events', events.length, events.map((e) => e.event).join(','))
if (events.length < 5) {
  console.error('FAIL')
  process.exit(1)
}
console.log('OK')
