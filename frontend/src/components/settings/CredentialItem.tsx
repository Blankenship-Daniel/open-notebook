'use client'

import { useState } from 'react'
import { Alert, AlertTitle, AlertDescription } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Key, AlertTriangle, Plug, Loader2, Check, X, Bot } from 'lucide-react'
import { useTranslation } from '@/lib/hooks/use-translation'
import { useDeleteModel, useTestModel } from '@/lib/hooks/use-models'
import { useCredential, useTestCredential } from '@/lib/hooks/use-credentials'
import { Credential } from '@/lib/api/credentials'
import { Model, ModelDefaults } from '@/lib/types/models'
import { MODEL_TYPES, getTypeIcon, getTypeLabel } from '@/lib/providers'
import { cn } from '@/lib/utils'
import { ModelTestResultDialog } from './ModelTestResultDialog'
import { CredentialFormDialog } from './CredentialFormDialog'
import { DeleteCredentialDialog } from './DeleteCredentialDialog'
import { DiscoverModelsDialog } from './DiscoverModelsDialog'
import { LatticeIcon } from '@/components/ui/lattice-icon'

interface CredentialItemProps {
  credential: Credential
  models: Model[]
  defaults: ModelDefaults | null
  allCredentials: Credential[]
}

export function CredentialItem({
  credential,
  models,
  defaults,
  allCredentials,
}: CredentialItemProps) {
  const { t } = useTranslation()
  const { testCredential, isPending: isTestPending, testResults } = useTestCredential()
  const { testModel, isPending: isModelTestPending, testingModelId, testResult: modelTestResult, testedModelName, clearResult: clearModelTestResult } = useTestModel()
  const deleteModel = useDeleteModel()
  const [editOpen, setEditOpen] = useState(false)
  const [deleteOpen, setDeleteOpen] = useState(false)
  const [discoverOpen, setDiscoverOpen] = useState(false)
  // Full credential data needed for edit form
  const { data: fullCredential } = useCredential(editOpen ? credential.id : '')

  const linkedModels = models.filter(m => m.credential === credential.id)
  const testResult = testResults[credential.id]

  // The jobs each model does, in plain words: one model can hold several defaults
  // (gemini-4-neon is chat, tools and long documents at once).
  const jobsByModel: Record<string, string[]> = {}
  if (defaults) {
    const jobs: Array<[string, string | null | undefined]> = [
      ['chat', defaults.default_chat_model],
      ['transformations', defaults.default_transformation_model],
      ['tools', defaults.default_tools_model],
      ['long documents', defaults.large_context_model],
      ['search', defaults.default_embedding_model],
      ['speech', defaults.default_text_to_speech_model],
      ['transcription', defaults.default_speech_to_text_model],
    ]
    for (const [job, modelId] of jobs) {
      if (modelId) (jobsByModel[modelId] ??= []).push(job)
    }
  }

  const disabled = !!credential.decryption_error

  return (
    <>
      <section className="space-y-4 border-t py-4" aria-label={credential.name}>
        <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
          <div className="flex min-w-0 items-baseline gap-3">
            <h3 className="truncate font-medium">{credential.name}</h3>
            {credential.has_api_key && (
              <span className="inline-flex shrink-0 items-center gap-1 text-sm text-muted-foreground">
                <Key className="h-3.5 w-3.5" />
                Key saved
              </span>
            )}
            {testResult && (
              <span
                role="status"
                className={cn(
                  'inline-flex shrink-0 items-center gap-1 text-sm',
                  testResult.success ? 'text-foreground' : 'text-(--color-alert)'
                )}
              >
                {testResult.success ? <Check className="h-3.5 w-3.5" /> : <X className="h-3.5 w-3.5" />}
                {testResult.success ? 'Connected' : 'Failed'}
              </span>
            )}
          </div>
          <div className="flex shrink-0 items-center gap-1">
            <Button
              variant="ghost" size="sm"
              onClick={() => testCredential(credential.id)}
              disabled={isTestPending || disabled}
              title={t('apiKeys.testConnection')}
            >
              {isTestPending ? <Loader2 className="h-4 w-4 animate-spin" /> : <Plug className="h-4 w-4" />}
              <span>{t('apiKeys.testShort')}</span>
            </Button>
            <Button
              variant="ghost" size="sm"
              onClick={() => setDiscoverOpen(true)}
              disabled={disabled}
              title={t('apiKeys.syncModels')}
            >
              <Bot className="h-4 w-4" />
              <span>{t('navigation.models')}</span>
            </Button>
            <Button variant="ghost" size="sm" onClick={() => setEditOpen(true)} disabled={disabled}>
              <LatticeIcon name="name" className="h-4 w-4" />
              <span>{t('common.edit')}</span>
            </Button>
            <Button
              variant="ghost" size="sm"
              onClick={() => setDeleteOpen(true)}
              className="text-(--color-alert) hover:bg-destructive/10 hover:text-(--color-alert)"
            >
              <LatticeIcon name="bin" className="h-4 w-4" />
              <span>{t('common.delete')}</span>
            </Button>
          </div>
        </div>

        {/* Decryption error warning */}
        {credential.decryption_error && (
          <Alert variant="destructive">
            <AlertTriangle className="h-4 w-4" />
            <AlertTitle>{t('apiKeys.decryptionError')}</AlertTitle>
            <AlertDescription>{t('apiKeys.decryptionErrorDescription')}</AlertDescription>
          </Alert>
        )}

        {/* Models, one row per kind. The ones doing a job lead their row, marked with the
            lattice's small triangle (how Harmonics marks a choice that is on) and their jobs
            said in words; the rest follow, quieter. */}
        {linkedModels.length > 0 && (
          <dl className="grid grid-cols-1 gap-x-6 gap-y-3 sm:grid-cols-[8rem_1fr]">
            {MODEL_TYPES
              .filter(type => linkedModels.some(m => m.type === type))
              .map(type => {
                const ofType = linkedModels
                  .filter(m => m.type === type)
                  .sort((a, b) => Number(!!jobsByModel[b.id]) - Number(!!jobsByModel[a.id]))
                return (
                  <div key={type} className="contents">
                    <dt className="inline-flex items-center gap-1.5 self-start pt-1.5 text-sm text-muted-foreground">
                      {getTypeIcon(type)}
                      {getTypeLabel(type)}
                    </dt>
                    <dd className="flex flex-wrap gap-2">
                      {ofType.map(model => {
                        const jobs = jobsByModel[model.id]
                        const testing = isModelTestPending && testingModelId === model.id
                        return (
                          <span
                            key={model.id}
                            className={cn(
                              'group/model inline-flex h-8 items-center gap-2 rounded-full border pl-3 pr-1 text-sm',
                              jobs
                                ? 'border-(--color-ink) bg-(--color-glass-key) text-foreground'
                                : 'border-(--color-rule) text-muted-foreground'
                            )}
                          >
                            {jobs && (
                              <span
                                aria-hidden
                                className="h-2 w-[0.433rem] shrink-0 bg-current [clip-path:polygon(0_0,100%_50%,0_100%)]"
                              />
                            )}
                            <span className={cn(jobs && 'font-medium')}>{model.name}</span>
                            {jobs && <span className="text-muted-foreground">{jobs.join(', ')}</span>}
                            <span className="inline-flex items-center opacity-0 transition-opacity group-hover/model:opacity-100 group-focus-within/model:opacity-100">
                              <button
                                type="button"
                                className="inline-flex size-6 items-center justify-center rounded-full hover:bg-accent"
                                onClick={() => testModel(model.id, model.name)}
                                disabled={testing}
                                aria-label={`${t('models.testModel')}: ${model.name}`}
                                title={t('models.testModel')}
                              >
                                {testing ? <Loader2 className="h-3 w-3 animate-spin" /> : <Plug className="h-3 w-3" />}
                              </button>
                              <button
                                type="button"
                                className="inline-flex size-6 items-center justify-center rounded-full hover:bg-accent hover:text-(--color-alert)"
                                onClick={() => deleteModel.mutate(model.id)}
                                aria-label={`${t('models.deleteModel')}: ${model.name}`}
                                title={t('models.deleteModel')}
                              >
                                <X className="h-3 w-3" />
                              </button>
                            </span>
                          </span>
                        )
                      })}
                    </dd>
                  </div>
                )
              })}
          </dl>
        )}
      </section>

      {/* Edit dialog */}
      {editOpen && (
        <CredentialFormDialog
          open={editOpen}
          onOpenChange={setEditOpen}
          provider={credential.provider}
          credential={fullCredential || credential}
        />
      )}

      {/* Delete dialog */}
      {deleteOpen && (
        <DeleteCredentialDialog
          open={deleteOpen}
          onOpenChange={setDeleteOpen}
          credential={credential}
          allCredentials={allCredentials}
        />
      )}

      {/* Discover models dialog */}
      {discoverOpen && (
        <DiscoverModelsDialog
          open={discoverOpen}
          onOpenChange={setDiscoverOpen}
          credential={credential}
        />
      )}

      {/* Model test result dialog */}
      <ModelTestResultDialog
        open={modelTestResult !== null}
        onOpenChange={(open) => { if (!open) clearModelTestResult() }}
        result={modelTestResult}
        modelName={testedModelName}
      />
    </>
  )
}
