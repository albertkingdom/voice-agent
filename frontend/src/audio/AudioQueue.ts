const PLAYBACK_SAMPLE_RATE = 24000

function base64ToInt16(b64: string): Int16Array {
  const binary = atob(b64)
  const buf = new Uint8Array(binary.length)
  for (let i = 0; i < binary.length; i++) buf[i] = binary.charCodeAt(i)
  return new Int16Array(buf.buffer)
}

export class AudioQueue {
  private ctx: AudioContext
  private nextPlayAt: number = 0
  private sources: AudioBufferSourceNode[] = []
  private startTime: number = 0
  private playbackStarted: boolean = false
  analyser: AnalyserNode

  onPlaybackStart: (() => void) | null = null
  onPlaybackEnd: (() => void) | null = null

  constructor() {
    this.ctx = new AudioContext({ sampleRate: PLAYBACK_SAMPLE_RATE })
    this.analyser = this.ctx.createAnalyser()
    this.analyser.fftSize = 256
    this.analyser.connect(this.ctx.destination)
  }

  enqueue(base64Pcm16: string): void {
    const int16 = base64ToInt16(base64Pcm16)
    const float32 = new Float32Array(int16.length)
    for (let i = 0; i < int16.length; i++) {
      float32[i] = int16[i] / 32768.0
    }

    const buffer = this.ctx.createBuffer(1, float32.length, PLAYBACK_SAMPLE_RATE)
    buffer.copyToChannel(float32, 0)

    const source = this.ctx.createBufferSource()
    source.buffer = buffer
    source.connect(this.analyser)

    const now = this.ctx.currentTime
    if (this.nextPlayAt < now) {
      this.nextPlayAt = now
      this.startTime = now
      this.playbackStarted = true
      this.onPlaybackStart?.()
    }

    source.start(this.nextPlayAt)
    const duration = float32.length / PLAYBACK_SAMPLE_RATE
    this.nextPlayAt += duration
    this.sources.push(source)

    source.onended = () => {
      this.sources = this.sources.filter((s) => s !== source)
      if (this.sources.length === 0) {
        this.onPlaybackEnd?.()
      }
    }
  }

  isPlaying(): boolean {
    return this.sources.length > 0
  }

  /** Stop all playback immediately and return how many ms were played. */
  interrupt(): number {
    const played = this.playbackStarted
      ? Math.round((this.ctx.currentTime - this.startTime) * 1000)
      : 0
    for (const s of this.sources) {
      try { s.stop() } catch { /* already stopped */ }
    }
    this.sources = []
    this.nextPlayAt = 0
    this.playbackStarted = false
    return Math.max(0, played)
  }

  close(): void {
    this.interrupt()
    this.ctx.close()
  }
}
