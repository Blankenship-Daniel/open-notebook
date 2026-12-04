'use client'

import { Suspense } from 'react'
import { AppShell } from '@/components/layout/AppShell'
import { LoadingSpinner } from '@/components/common/LoadingSpinner'
import { PlaygroundStage } from '@/components/playground/PlaygroundStage'

export default function PlaygroundPage() {
  return (
    <AppShell>
      {/* useSearchParams (the board in the address) needs a Suspense boundary. */}
      <Suspense
        fallback={
          <div className="flex flex-1 items-center justify-center">
            <LoadingSpinner />
          </div>
        }
      >
        <PlaygroundStage />
      </Suspense>
    </AppShell>
  )
}
