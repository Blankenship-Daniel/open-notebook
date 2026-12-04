'use client'

import { useState } from 'react'
import { ChevronDown } from 'lucide-react'
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuSub,
  DropdownMenuSubContent,
  DropdownMenuSubTrigger,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { useTranslation } from '@/lib/hooks/use-translation'
import type { PlaygroundBoardSummary } from '@/lib/types/playground'

interface BoardMenuProps {
  name: string
  /** False until the board has been saved (nothing to duplicate, clear or delete yet). */
  saved: boolean
  paneCount: number
  boards: PlaygroundBoardSummary[]
  currentId: string | null
  onRename: (name: string) => void
  onDuplicate: () => void
  onNew: () => void
  onSwitch: (id: string) => void
  onClear: () => void
  onDelete: () => void
}

/**
 * The board's name, and the menu on it. What would lose work (clear, delete)
 * sits at the foot of the menu and asks first, with Cancel as the default.
 */
export function BoardMenu({
  name,
  saved,
  paneCount,
  boards,
  currentId,
  onRename,
  onDuplicate,
  onNew,
  onSwitch,
  onClear,
  onDelete,
}: BoardMenuProps) {
  const { t } = useTranslation()
  const [renaming, setRenaming] = useState(false)
  const [draft, setDraft] = useState(name)
  const [confirm, setConfirm] = useState<'clear' | 'delete' | null>(null)
  const others = boards.filter((b) => b.id !== currentId)

  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <button type="button" className="pg-board-name" aria-label={t('playground.boardMenu')}>
            <span>{name}</span>
            <ChevronDown className="h-3.5 w-3.5 flex-none" />
          </button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="start" className="glass w-60">
          <DropdownMenuItem
            onSelect={() => {
              setDraft(name)
              setRenaming(true)
            }}
          >
            {t('playground.rename')}
          </DropdownMenuItem>
          <DropdownMenuItem disabled={!saved} onSelect={onDuplicate}>
            {t('playground.duplicate')}
          </DropdownMenuItem>
          <DropdownMenuItem onSelect={onNew}>{t('playground.newBoard')}</DropdownMenuItem>
          <DropdownMenuSeparator />
          <DropdownMenuSub>
            <DropdownMenuSubTrigger>{t('playground.switchBoard')}</DropdownMenuSubTrigger>
            <DropdownMenuSubContent className="glass max-h-80 w-60 overflow-y-auto">
              {others.length === 0 ? (
                <DropdownMenuItem disabled>{t('playground.noOtherBoards')}</DropdownMenuItem>
              ) : (
                others.map((b) => (
                  <DropdownMenuItem key={b.id} onSelect={() => onSwitch(b.id)}>
                    <span className="truncate">{b.name}</span>
                  </DropdownMenuItem>
                ))
              )}
            </DropdownMenuSubContent>
          </DropdownMenuSub>
          <DropdownMenuSeparator />
          <DropdownMenuItem
            variant="destructive"
            disabled={!saved || paneCount === 0}
            onSelect={() => setConfirm('clear')}
          >
            {t('playground.clearBoard')}
          </DropdownMenuItem>
          <DropdownMenuItem variant="destructive" disabled={!saved} onSelect={() => setConfirm('delete')}>
            {t('playground.deleteBoard')}
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>

      <Dialog open={renaming} onOpenChange={setRenaming}>
        <DialogContent className="sm:max-w-sm">
          <form
            onSubmit={(e) => {
              e.preventDefault()
              const next = draft.trim()
              if (next) onRename(next)
              setRenaming(false)
            }}
          >
            <DialogHeader>
              <DialogTitle>{t('playground.renameTitle')}</DialogTitle>
            </DialogHeader>
            <div className="my-4 grid gap-2">
              <Label htmlFor="playground-board-name">{t('playground.boardName')}</Label>
              <Input
                id="playground-board-name"
                value={draft}
                maxLength={120}
                onChange={(e) => setDraft(e.target.value)}
                autoFocus
              />
            </div>
            <DialogFooter>
              <Button type="button" variant="ghost" onClick={() => setRenaming(false)}>
                {t('common.cancel')}
              </Button>
              <Button type="submit" disabled={!draft.trim()}>
                {t('common.save')}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      <AlertDialog open={confirm !== null} onOpenChange={(open) => !open && setConfirm(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              {confirm === 'delete' ? t('playground.deleteTitle') : t('playground.clearTitle')}
            </AlertDialogTitle>
            <AlertDialogDescription>
              {confirm === 'delete'
                ? t('playground.deleteDescription')
                : t('playground.clearDescription', { count: paneCount })}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel autoFocus>{t('common.cancel')}</AlertDialogCancel>
            <AlertDialogAction
              className="bg-destructive text-white hover:bg-destructive/90"
              onClick={() => {
                if (confirm === 'delete') onDelete()
                else onClear()
                setConfirm(null)
              }}
            >
              {confirm === 'delete' ? t('common.delete') : t('playground.clear')}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  )
}
