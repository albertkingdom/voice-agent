import { useCallback, useEffect, useRef, useState } from 'react'
import { WsMessage } from '../types'

const WS_URL = '/ws/voice'
const RECONNECT_DELAY_MS = 2000
const MAX_RECONNECTS = 5

export interface UseVoiceSocketOptions {
  onMessage: (msg: WsMessage) => void
  onConnected?: () => void
  onDisconnected?: () => void
}

export function useVoiceSocket({ onMessage, onConnected, onDisconnected }: UseVoiceSocketOptions) {
  const wsRef = useRef<WebSocket | null>(null)
  const reconnectCount = useRef(0)
  const reconnectTimer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const destroyed = useRef(false)
  const [connected, setConnected] = useState(false)

  // Keep callbacks in refs so connect() closure never goes stale
  const onMessageRef = useRef(onMessage)
  const onConnectedRef = useRef(onConnected)
  const onDisconnectedRef = useRef(onDisconnected)
  useEffect(() => { onMessageRef.current = onMessage }, [onMessage])
  useEffect(() => { onConnectedRef.current = onConnected }, [onConnected])
  useEffect(() => { onDisconnectedRef.current = onDisconnected }, [onDisconnected])

  const connect = useCallback(() => {
    if (destroyed.current) return
    if (wsRef.current?.readyState === WebSocket.OPEN) return
    if (wsRef.current?.readyState === WebSocket.CONNECTING) return

    const ws = new WebSocket(WS_URL)
    wsRef.current = ws

    ws.onopen = () => {
      if (destroyed.current) { ws.close(); return }
      reconnectCount.current = 0
      setConnected(true)
      onConnectedRef.current?.()
    }

    ws.onmessage = (e: MessageEvent<string>) => {
      try {
        const msg = JSON.parse(e.data) as WsMessage
        onMessageRef.current(msg)
      } catch { /* ignore */ }
    }

    ws.onclose = () => {
      setConnected(false)
      onDisconnectedRef.current?.()
      if (!destroyed.current && reconnectCount.current < MAX_RECONNECTS) {
        reconnectCount.current++
        reconnectTimer.current = setTimeout(connect, RECONNECT_DELAY_MS)
      }
    }

    ws.onerror = () => { ws.close() }
  }, [])

  const send = useCallback((msg: WsMessage) => {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify(msg))
    }
  }, [])

  useEffect(() => {
    destroyed.current = false
    reconnectCount.current = 0
    connect()

    return () => {
      destroyed.current = true
      if (reconnectTimer.current) clearTimeout(reconnectTimer.current)
      // Close gracefully; if still CONNECTING the browser warning is cosmetic only
      wsRef.current?.close()
      wsRef.current = null
    }
  }, [connect])

  return { send, connected }
}
