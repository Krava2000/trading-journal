"use client"

import * as React from "react"
import { createContext, useContext, useState, useCallback, useRef } from "react"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
  DialogFooter,
} from "@/components/ui/dialog"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { useT } from "@/lib/useT"

interface ConfirmOptions {
  title?: string
  description: string
  confirmLabel?: string
  cancelLabel?: string
  variant?: "default" | "destructive"
  /** If set, user must type this word to enable the confirm button */
  requireText?: string
}

interface ConfirmContextType {
  confirm: (options: ConfirmOptions) => Promise<boolean>
}

const ConfirmContext = createContext<ConfirmContextType | null>(null)

export function useConfirm() {
  const ctx = useContext(ConfirmContext)
  if (!ctx) throw new Error("useConfirm must be used within ConfirmProvider")
  return ctx.confirm
}

export function ConfirmProvider({ children }: { children: React.ReactNode }) {
  const t = useT()
  const [open, setOpen] = useState(false)
  const [options, setOptions] = useState<ConfirmOptions>({
    description: "",
  })
  const [inputValue, setInputValue] = useState("")
  const resolveRef = useRef<((value: boolean) => void) | null>(null)

  const confirm = useCallback((opts: ConfirmOptions): Promise<boolean> => {
    setOptions(opts)
    setInputValue("")
    setOpen(true)
    return new Promise<boolean>((resolve) => {
      resolveRef.current = resolve
    })
  }, [])

  function handleClose(result: boolean) {
    setOpen(false)
    setInputValue("")
    resolveRef.current?.(result)
    resolveRef.current = null
  }

  const requireMatch = options.requireText
    ? inputValue.toLowerCase() === options.requireText.toLowerCase()
    : true

  return (
    <ConfirmContext.Provider value={{ confirm }}>
      {children}
      <Dialog
        open={open}
        onOpenChange={(o) => {
          if (!o) handleClose(false)
        }}
      >
        <DialogContent showCloseButton={false} className="sm:max-w-sm">
          <DialogHeader>
            {options.title && <DialogTitle>{options.title}</DialogTitle>}
            <DialogDescription className="whitespace-pre-line">
              {options.description}
            </DialogDescription>
          </DialogHeader>
          {options.requireText && (
            <div className="space-y-2">
              <p className="text-sm text-muted-foreground">
                {t("modal.typeToConfirm", { word: "__WORD__" }).split("__WORD__").map((part, i, arr) => (
                  <React.Fragment key={i}>
                    {part}
                    {i < arr.length - 1 && (
                      <span className="font-semibold text-destructive">{options.requireText}</span>
                    )}
                  </React.Fragment>
                ))}
              </p>
              <Input
                value={inputValue}
                onChange={(e) => setInputValue(e.target.value)}
                placeholder={options.requireText}
                autoFocus
              />
            </div>
          )}
          <DialogFooter>
            <Button variant="outline" onClick={() => handleClose(false)}>
              {options.cancelLabel || t("modal.cancel")}
            </Button>
            <Button
              variant={options.variant === "destructive" ? "destructive" : "default"}
              onClick={() => handleClose(true)}
              disabled={!requireMatch}
            >
              {options.confirmLabel || t("modal.confirm")}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </ConfirmContext.Provider>
  )
}
