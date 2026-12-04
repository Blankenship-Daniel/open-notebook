'use client'

import { useState } from 'react'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Plus, Check } from 'lucide-react'
import { useTranslation } from '@/lib/hooks/use-translation'
import { Credential } from '@/lib/api/credentials'
import { ProviderInfo } from '@/lib/api/providers'
import { Model, ModelDefaults } from '@/lib/types/models'
import { getTypeIcon, getTypeLabel } from '@/lib/providers'
import { cn } from '@/lib/utils'
import { CredentialFormDialog } from './CredentialFormDialog'
import { CredentialItem } from './CredentialItem'

interface ProviderSectionProps {
  provider: ProviderInfo
  credentials: Credential[]
  models: Model[]
  defaults: ModelDefaults | null
  allCredentials: Credential[]
  encryptionReady: boolean
}

// One provider, as a Harmonics plate: its name, whether it is connected, what it can do (said
// once, in words), then each saved key as a row under a rule. Nothing is colour-coded: a kind of
// model this provider has models for is in ink, one it could serve but has none for is soft.
export function ProviderSection({
  provider,
  credentials,
  models,
  defaults,
  allCredentials,
  encryptionReady,
}: ProviderSectionProps) {
  const { t } = useTranslation()
  const [addOpen, setAddOpen] = useState(false)

  const displayName = provider.display_name || provider.name
  const modalities = provider.modalities.length > 0 ? provider.modalities : ['language']
  const hasCredentials = credentials.length > 0

  const providerModels = models.filter(m => credentials.some(c => c.id === m.credential))
  const activeTypes = new Set<string>(providerModels.map(m => m.type))

  return (
    <Card className={cn('gap-0', !hasCredentials && 'bg-transparent shadow-none')}>
      <CardHeader className="gap-1.5">
        <div className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1">
          <CardTitle
            className={cn('text-2xl capitalize', !hasCredentials && 'text-muted-foreground')}
          >
            {displayName}
          </CardTitle>
          {hasCredentials ? (
            <span className="inline-flex items-center gap-1.5 text-sm text-foreground">
              <Check className="h-3.5 w-3.5" />
              {t('apiKeys.configured')}
            </span>
          ) : (
            <span className="text-sm text-muted-foreground">{t('apiKeys.notConfigured')}</span>
          )}
        </div>
        <ul className="flex flex-wrap gap-x-4 gap-y-1 text-sm" aria-label={displayName}>
          {modalities.map(type => (
            <li
              key={type}
              className={cn(
                'inline-flex items-center gap-1.5',
                activeTypes.has(type) ? 'text-foreground' : 'text-muted-foreground/70'
              )}
            >
              {getTypeIcon(type)}
              <span>{getTypeLabel(type)}</span>
            </li>
          ))}
        </ul>
      </CardHeader>

      <CardContent className="mt-5">
        {credentials.map(cred => (
          <CredentialItem
            key={cred.id}
            credential={cred}
            models={models}
            defaults={defaults}
            allCredentials={allCredentials}
          />
        ))}

        <div className={cn(hasCredentials && 'border-t pt-4')}>
          <Button
            variant="outline"
            size="sm"
            onClick={() => setAddOpen(true)}
            disabled={!encryptionReady}
          >
            <Plus className="h-4 w-4" />
            {t('apiKeys.addConfig')}
          </Button>
        </div>
      </CardContent>

      {addOpen && (
        <CredentialFormDialog
          open={addOpen}
          onOpenChange={setAddOpen}
          provider={provider.name}
        />
      )}
    </Card>
  )
}
