export async function readOrderStream(
  response: Response,
  receive: (event: string, data: unknown) => void,
) {
  if (!response.body ||
      response.headers.get('content-type')?.split(';')[0].trim() !== 'text/event-stream') {
    throw new Error('Invalid tracking stream')
  }

  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
  let buffer = ''
  let event = ''
  let data: string[] = []

  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) return

      buffer += value
      if (buffer.length > 1048576) throw new Error('Tracking frame too large')

      let end: number
      while ((end = buffer.search(/[\r\n]/)) >= 0) {
        if (end === buffer.length - 1 && buffer[end] === '\r') break
        const line = buffer.slice(0, end)
        buffer = buffer.slice(end + (buffer.startsWith('\r\n', end) ? 2 : 1))

        if (line.startsWith('event:')) event = line.slice(6).trim()
        if (line.startsWith('data:')) data.push(line.slice(5).trimStart())
        if (line) continue

        if (data.length) receive(event, JSON.parse(data.join('\n')))
        event = ''
        data = []
      }
    }
  } finally {
    await reader.cancel().catch(() => {})
  }
}
