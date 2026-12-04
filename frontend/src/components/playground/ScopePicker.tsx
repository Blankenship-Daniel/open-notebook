'use client'

import { ChevronDown } from 'lucide-react'
import { Checkbox } from '@/components/ui/checkbox'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { useNotebooks } from '@/lib/hooks/use-notebooks'
import { useTranslation } from '@/lib/hooks/use-translation'

interface ScopePickerProps {
  /** The notebooks the agent may use; empty means all of them. */
  value: string[]
  onChange: (ids: string[]) => void
}

/** Which notebooks the agent draws on: all of them, or the ones ticked. */
export function ScopePicker({ value, onChange }: ScopePickerProps) {
  const { t } = useTranslation()
  const { data: notebooks = [] } = useNotebooks(false)
  const all = value.length === 0
  const label = all ? t('playground.scopeAll') : t('playground.scopeSome', { count: value.length })

  const toggle = (id: string) => {
    if (all) return onChange([id])
    const next = value.includes(id) ? value.filter((v) => v !== id) : [...value, id]
    onChange(next) // none left means all again
  }

  return (
    <Popover>
      <PopoverTrigger asChild>
        <button type="button" className="pg-chip glass" data-glass="clear" aria-label={t('playground.scopeTitle')}>
          <span>{label}</span>
          <ChevronDown className="h-3.5 w-3.5 flex-none" />
        </button>
      </PopoverTrigger>
      <PopoverContent align="end" className="glass w-72 p-2">
        <p className="px-2 pb-2 pt-1 text-sm font-semibold">{t('playground.scopeTitle')}</p>
        <div className="pg-scope-list">
          <label className="pg-scope-row">
            <Checkbox checked={all} onCheckedChange={() => onChange([])} />
            <span>
              {t('playground.scopeAll')}
              <span className="block text-xs opacity-70">{t('playground.scopeAllHint')}</span>
            </span>
          </label>
          {notebooks.map((nb) => (
            <label key={nb.id} className="pg-scope-row">
              <Checkbox checked={!all && value.includes(nb.id)} onCheckedChange={() => toggle(nb.id)} />
              <span title={nb.name}>{nb.name}</span>
            </label>
          ))}
        </div>
      </PopoverContent>
    </Popover>
  )
}
