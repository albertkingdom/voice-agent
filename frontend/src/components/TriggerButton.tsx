import { motion } from 'motion/react'
import { SessionState } from '../types'

const STATE_COLORS: Record<SessionState, string> = {
  idle: '#2a2a2a',
  listening: '#00ff9d',
  thinking: '#ffaa00',
  speaking: '#00aaff',
}

interface TriggerButtonProps {
  state: SessionState
  micActive: boolean
  onToggle: () => void
}

export function TriggerButton({ state, micActive, onToggle }: TriggerButtonProps) {
  const color = STATE_COLORS[state]
  const isActive = state !== 'idle'
  const label = micActive ? 'TAP TO STOP' : 'TAP TO TALK'

  return (
    <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: '16px', userSelect: 'none' }}>
      <motion.button
        onClick={onToggle}
        style={{
          width: 120,
          height: 120,
          borderRadius: '50%',
          border: `2px solid ${color}`,
          background: isActive ? `${color}22` : 'transparent',
          cursor: 'pointer',
          outline: 'none',
          position: 'relative',
          touchAction: 'none',
        }}
        animate={{
          boxShadow: isActive
            ? [`0 0 0 0 ${color}66`, `0 0 0 24px ${color}00`]
            : `0 0 0 0 ${color}00`,
          borderColor: color,
        }}
        transition={
          isActive
            ? { boxShadow: { duration: 1, repeat: Infinity, ease: 'easeOut' } }
            : { duration: 0.3 }
        }
      >
        <motion.div
          style={{
            width: 16,
            height: 16,
            borderRadius: micActive ? '3px' : '50%',
            background: color,
            position: 'absolute',
            inset: 0,
            margin: 'auto',
          }}
          animate={{ scale: isActive ? [1, 1.3, 1] : 1 }}
          transition={
            isActive
              ? { duration: 0.8, repeat: Infinity, ease: 'easeInOut' }
              : { duration: 0.3 }
          }
        />
      </motion.button>

      <span style={{ fontFamily: 'var(--font-mono)', fontSize: '11px', letterSpacing: '0.15em', color, transition: 'color 0.3s' }}>
        {label}
      </span>
    </div>
  )
}
