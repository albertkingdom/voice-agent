const SAMPLE_RATE = 16000
const CHUNK_INTERVAL_MS = 100

export class AudioRecorder {
  private ctx: AudioContext | null = null
  private stream: MediaStream | null = null
  private source: MediaStreamAudioSourceNode | null = null
  private processor: ScriptProcessorNode | null = null
  private intervalId: ReturnType<typeof setInterval> | null = null
  private buffer: Int16Array[] = []
  private analyser: AnalyserNode | null = null

  onChunk: ((pcm16: ArrayBuffer) => void) | null = null
  onStop: (() => void) | null = null
  onError: ((err: Error) => void) | null = null

  get analyserNode(): AnalyserNode | null {
    return this.analyser
  }

  async start(): Promise<void> {
    try {
      this.stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          sampleRate: SAMPLE_RATE,
        },
      })
    } catch (err) {
      this.onError?.(err instanceof Error ? err : new Error('Microphone access denied'))
      return
    }

    this.ctx = new AudioContext({ sampleRate: SAMPLE_RATE })
    this.source = this.ctx.createMediaStreamSource(this.stream)

    this.analyser = this.ctx.createAnalyser()
    this.analyser.fftSize = 256
    this.source.connect(this.analyser)

    // ScriptProcessor for PCM16 extraction
    this.processor = this.ctx.createScriptProcessor(4096, 1, 1)
    this.source.connect(this.processor)
    this.processor.connect(this.ctx.destination)

    this.processor.onaudioprocess = (e) => {
      const float32 = e.inputBuffer.getChannelData(0)
      const int16 = new Int16Array(float32.length)
      for (let i = 0; i < float32.length; i++) {
        const s = Math.max(-1, Math.min(1, float32[i]))
        int16[i] = s < 0 ? s * 0x8000 : s * 0x7fff
      }
      this.buffer.push(int16)
    }

    // Send chunks every 100ms
    this.intervalId = setInterval(() => {
      if (this.buffer.length === 0) return
      const merged = mergeInt16Arrays(this.buffer)
      this.buffer = []
      const maxAmp = merged.reduce((m, v) => Math.max(m, Math.abs(v)), 0)
      console.debug(`[AudioRecorder] chunk ${merged.length} samples, maxAmp=${maxAmp}`)
      this.onChunk?.(merged.buffer)
    }, CHUNK_INTERVAL_MS)
  }

  stop(): void {
    if (this.intervalId) {
      clearInterval(this.intervalId)
      this.intervalId = null
    }
    // Flush remaining buffer
    if (this.buffer.length > 0 && this.onChunk) {
      const merged = mergeInt16Arrays(this.buffer)
      this.onChunk(merged.buffer)
      this.buffer = []
    }
    this.processor?.disconnect()
    this.source?.disconnect()
    this.analyser?.disconnect()
    this.stream?.getTracks().forEach((t) => t.stop())
    this.ctx?.close()
    this.processor = null
    this.source = null
    this.analyser = null
    this.stream = null
    this.ctx = null
    this.onStop?.()
  }
}

function mergeInt16Arrays(arrays: Int16Array[]): Int16Array {
  const total = arrays.reduce((sum, a) => sum + a.length, 0)
  const out = new Int16Array(total)
  let offset = 0
  for (const a of arrays) {
    out.set(a, offset)
    offset += a.length
  }
  return out
}
