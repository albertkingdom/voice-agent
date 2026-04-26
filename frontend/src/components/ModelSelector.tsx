import { AnimatePresence, motion } from 'motion/react'
import { useState } from 'react'
import { ModelInfo } from '../types'

const TYPE_COLORS = {
  cloud: '#00aaff',
  local: '#00ff9d',
  auto: '#ffaa00',
}

interface ModelSelectorProps {
  models: ModelInfo[]
  selectedId: string
  onSelect: (id: string) => void
}

export function ModelSelector({ models, selectedId, onSelect }: ModelSelectorProps) {
  const [open, setOpen] = useState(false)
  const selected = models.find((m) => m.id === selectedId)

  function handleSelect(model: ModelInfo) {
    if (!model.available) return
    onSelect(model.id)
    setOpen(false)
  }

  return (
    <div style={{ position: 'fixed', bottom: 0, left: 0, right: 0, display: 'flex', flexDirection: 'column', alignItems: 'center', padding: '0 0 32px' }}>
      <button
        onClick={() => setOpen((v) => !v)}
        style={{
          background: 'none',
          border: '1px solid var(--border)',
          borderRadius: '20px',
          padding: '6px 16px',
          cursor: 'pointer',
          display: 'flex',
          alignItems: 'center',
          gap: '8px',
        }}
      >
        {selected && (
          <span style={{ display: 'inline-block', width: 8, height: 8, borderRadius: '50%', background: TYPE_COLORS[selected.type] }} />
        )}
        <span style={{ fontFamily: 'var(--font-mono)', fontSize: '12px', color: 'var(--text)' }}>
          {selected?.label ?? 'Select Model'}
        </span>
        <span style={{ color: 'var(--text-dim)', fontSize: '10px' }}>{open ? '▲' : '▼'}</span>
      </button>

      <AnimatePresence>
        {open && (
          <motion.div
            initial={{ opacity: 0, y: 10 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: 10 }}
            transition={{ duration: 0.15 }}
            style={{
              position: 'absolute',
              bottom: '72px',
              background: 'var(--surface)',
              border: '1px solid var(--border)',
              borderRadius: '12px',
              padding: '8px',
              minWidth: '220px',
              display: 'flex',
              flexDirection: 'column',
              gap: '4px',
            }}
          >
            {models.map((model) => (
              <button
                key={model.id}
                onClick={() => handleSelect(model)}
                disabled={!model.available}
                style={{
                  background: model.id === selectedId ? 'var(--surface-2)' : 'none',
                  border: 'none',
                  borderRadius: '8px',
                  padding: '10px 12px',
                  cursor: model.available ? 'pointer' : 'not-allowed',
                  display: 'flex',
                  alignItems: 'center',
                  gap: '10px',
                  opacity: model.available ? 1 : 0.4,
                  textAlign: 'left',
                }}
              >
                <span style={{ width: 8, height: 8, borderRadius: '50%', background: TYPE_COLORS[model.type], flexShrink: 0 }} />
                <span style={{ fontFamily: 'var(--font-mono)', fontSize: '12px', color: 'var(--text)' }}>
                  {model.label}
                </span>
                {!model.available && (
                  <span style={{ fontSize: '10px', color: 'var(--text-dim)', marginLeft: 'auto' }}>offline</span>
                )}
              </button>
            ))}
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  )
}
