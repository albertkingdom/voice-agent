import { useEffect, useRef } from 'react'

interface WaveformProps {
  analyser: AnalyserNode | null
  color: string
  active: boolean
}

export function Waveform({ analyser, color, active }: WaveformProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const rafRef = useRef<number>(0)

  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas) return
    const ctx = canvas.getContext('2d')!

    function draw() {
      rafRef.current = requestAnimationFrame(draw)
      const { width, height } = canvas!

      // Background — noticeably different from page bg (#0a0a0a)
      ctx.fillStyle = '#1c1c1c'
      ctx.fillRect(0, 0, width, height)

      if (!analyser || !active) {
        // flat line
        ctx.beginPath()
        ctx.strokeStyle = color
        ctx.globalAlpha = 0.7
        ctx.lineWidth = 1.5
        ctx.moveTo(0, height / 2)
        ctx.lineTo(width, height / 2)
        ctx.stroke()
        ctx.globalAlpha = 1
        return
      }

      const bufferLength = analyser.frequencyBinCount
      const dataArray = new Uint8Array(bufferLength)
      analyser.getByteTimeDomainData(dataArray)

      ctx.beginPath()
      ctx.strokeStyle = color
      ctx.lineWidth = 2
      ctx.shadowColor = color
      ctx.shadowBlur = 6

      const sliceWidth = width / bufferLength
      let x = 0
      for (let i = 0; i < bufferLength; i++) {
        const v = dataArray[i] / 128.0
        const y = (v * height) / 2
        if (i === 0) ctx.moveTo(x, y)
        else ctx.lineTo(x, y)
        x += sliceWidth
      }
      ctx.lineTo(width, height / 2)
      ctx.stroke()
      ctx.shadowBlur = 0
    }

    draw()
    return () => cancelAnimationFrame(rafRef.current)
  }, [analyser, color, active])

  return (
    <canvas
      ref={canvasRef}
      width={400}
      height={80}
      style={{ width: '100%', height: '80px', borderRadius: '6px', display: 'block' }}
    />
  )
}
