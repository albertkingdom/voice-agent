import { useCallback, useEffect, useRef, useState } from 'react'
import { AudioQueue } from '../audio/AudioQueue'
import { AudioRecorder } from '../audio/AudioRecorder'
import { useVoiceSocket } from '../hooks/useVoiceSocket'
import { ModelInfo, SessionState, WsMessage } from '../types'
import { ModelSelector } from './ModelSelector'
import { TriggerButton } from './TriggerButton'
import { Waveform } from './Waveform'

const STORAGE_KEY = 'voice_agent_model'

function arrayBufferToBase64(buf: ArrayBuffer): string {
  const bytes = new Uint8Array(buf)
  let binary = ''
  for (let i = 0; i < bytes.byteLength; i++) binary += String.fromCharCode(bytes[i])
  return btoa(binary)
}

export function VoiceSession() {
  const [sessionState, setSessionState] = useState<SessionState>('idle')
  const [micActive, setMicActive] = useState(false)
  const [models, setModels] = useState<ModelInfo[]>([])
  const [selectedModel, setSelectedModel] = useState<string>(
    () => localStorage.getItem(STORAGE_KEY) ?? 'auto',
  )
  const [errorMsg, setErrorMsg] = useState<string | null>(null)
  const [inputAnalyser, setInputAnalyser] = useState<AnalyserNode | null>(null)
  const [outputAnalyser, setOutputAnalyser] = useState<AnalyserNode | null>(null)

  const recorderRef = useRef<AudioRecorder | null>(null)
  const queueRef = useRef<AudioQueue | null>(null)
  const micActiveRef = useRef(false)
  const sendRef = useRef<((msg: WsMessage) => void) | null>(null)
  // Resolved provider id once session_started fires. Local providers (e.g.
  // glm4-local) need front-end echo gating; cloud providers handle echo
  // server-side and need mic chunks during playback for barge-in.
  const activeProviderRef = useRef<string | null>(null)

  useEffect(() => {
    fetch('/api/models')
      .then((r) => r.json())
      .then((data: { models: ModelInfo[] }) => setModels(data.models))
      .catch(() => {})
  }, [])

  const handleWsMessage = useCallback((msg: WsMessage) => {
    if (msg.type === 'audio_chunk' && msg.data) {
      if (!queueRef.current) {
        const q = new AudioQueue()
        queueRef.current = q
        q.onPlaybackStart = () => setSessionState('speaking')
        q.onPlaybackEnd = () => setSessionState(micActiveRef.current ? 'listening' : 'idle')
        setOutputAnalyser(q.analyser)
      }
      queueRef.current.enqueue(msg.data)
      setSessionState('speaking')
    } else if (msg.type === 'interrupt') {
      const ms = queueRef.current?.interrupt() ?? 0
      sendRef.current?.({ type: 'audio_end_ms', ms })
      setSessionState('listening')
    } else if (msg.type === 'turn_end') {
      // If audio still buffered, let onPlaybackEnd handle the transition
      if (!queueRef.current?.isPlaying()) {
        setSessionState(micActiveRef.current ? 'listening' : 'idle')
      }
    } else if (msg.type === 'session_started') {
      setErrorMsg(null)
      activeProviderRef.current = msg.model ?? null
    } else if (msg.type === 'model_info') {
      activeProviderRef.current = msg.model ?? null
    } else if (msg.type === 'error') {
      setErrorMsg(msg.message ?? 'Unknown error')
    }
  }, [])

  const { send, connected } = useVoiceSocket({
    onMessage: handleWsMessage,
    onConnected: () => setErrorMsg(null),
    onDisconnected: () => {
      setSessionState('idle')
      setMicActive(false)
      micActiveRef.current = false
    },
  })

  useEffect(() => { sendRef.current = send }, [send])

  async function openMic() {
    const recorder = new AudioRecorder()
    recorderRef.current = recorder

    recorder.onChunk = (buf) => {
      // Echo guard for local providers only (Issue #4): GLM has no
      // server-side AEC/VAD so mic must be muted during playback to
      // prevent the model's own audio from re-entering its VAD.
      // OpenAI Realtime relies on mic chunks during playback for
      // semantic VAD barge-in detection — gating those would break
      // interrupt entirely. Cloud providers handle echo server-side.
      const needsGuard = activeProviderRef.current === 'glm4-local'
      if (needsGuard && queueRef.current?.isPlaying()) return
      sendRef.current?.({ type: 'audio_chunk', data: arrayBufferToBase64(buf) })
    }
    recorder.onStop = () => setInputAnalyser(null)
    recorder.onError = (err) => {
      setErrorMsg(err.message)
      closeMic()
    }

    await recorder.start()
    setInputAnalyser(recorder.analyserNode)
    send({ type: 'start_session', model: selectedModel })
    setSessionState('listening')
  }

  function closeMic() {
    recorderRef.current?.stop()
    recorderRef.current = null
    queueRef.current?.interrupt()
    micActiveRef.current = false
    activeProviderRef.current = null
    setMicActive(false)
    setSessionState('idle')
  }

  async function onToggle() {
    if (!connected) return
    setErrorMsg(null)

    if (!micActive) {
      setMicActive(true)
      micActiveRef.current = true
      await openMic()
    } else {
      closeMic()
    }
  }

  function handleModelSelect(id: string) {
    setSelectedModel(id)
    localStorage.setItem(STORAGE_KEY, id)
    if (micActive) {
      send({ type: 'switch_model', model: id })
    }
  }

  return (
    <div
      style={{
        height: '100%',
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        justifyContent: 'center',
        padding: '24px',
        gap: '32px',
        position: 'relative',
      }}
    >
      <div style={{ textAlign: 'center' }}>
        <h1 style={{ fontFamily: 'var(--font-display)', fontSize: '22px', color: 'var(--primary)', letterSpacing: '0.05em' }}>
          VOICE AGENT
        </h1>
        <p style={{ fontSize: '10px', color: 'var(--text-dim)', marginTop: '4px', letterSpacing: '0.1em' }}>
          {connected ? 'CONNECTED' : 'CONNECTING...'}
        </p>
      </div>

      <div style={{ width: '100%', maxWidth: '400px', display: 'flex', flexDirection: 'column', gap: '12px' }}>
        <div style={{ fontSize: '9px', color: 'var(--text-dim)', letterSpacing: '0.12em' }}>INPUT</div>
        <Waveform analyser={inputAnalyser} color="#00ff9d" active={sessionState === 'listening'} />
        <div style={{ fontSize: '9px', color: 'var(--text-dim)', letterSpacing: '0.12em' }}>OUTPUT</div>
        <Waveform analyser={outputAnalyser} color="#00aaff" active={sessionState === 'speaking'} />
      </div>

      {errorMsg && (
        <div style={{ fontSize: '11px', color: 'var(--error)', fontFamily: 'var(--font-mono)', textAlign: 'center', maxWidth: '280px' }}>
          {errorMsg}
        </div>
      )}

      <TriggerButton state={sessionState} micActive={micActive} onToggle={onToggle} />

      <ModelSelector models={models} selectedId={selectedModel} onSelect={handleModelSelect} />
    </div>
  )
}
