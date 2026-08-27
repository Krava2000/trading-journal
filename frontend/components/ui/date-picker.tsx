"use client"

import * as React from "react"
import { createPortal } from "react-dom"
import { format, parse, isValid } from "date-fns"
import { CalendarIcon } from "lucide-react"

import { cn } from "@/lib/utils"
import { Button } from "@/components/ui/button"
import { Calendar } from "@/components/ui/calendar"

export interface DatePickerProps {
  value?: string
  onChange: (value: string) => void
  placeholder?: string
  className?: string
}

function DatePicker({
  value,
  onChange,
  placeholder = "Pick a date",
  className,
}: DatePickerProps) {
  const [open, setOpen] = React.useState(false)
  const [pos, setPos] = React.useState({ top: 0, left: 0 })
  const triggerRef = React.useRef<HTMLButtonElement>(null)

  const selectedDate = React.useMemo(() => {
    if (!value) return undefined
    const parsed = parse(value, "yyyy-MM-dd", new Date())
    return isValid(parsed) ? parsed : undefined
  }, [value])

  function openCalendar() {
    if (triggerRef.current) {
      const rect = triggerRef.current.getBoundingClientRect()
      const calWidth = 288 // approximate calendar width
      const calHeight = 340 // approximate calendar height
      const left = Math.min(rect.left, window.innerWidth - calWidth - 8)
      // Open below by default; flip above when there is no room below
      // (bottom half of a phone screen), and clamp to the viewport top.
      let top = rect.bottom + 4
      if (top + calHeight > window.innerHeight - 8) {
        top = Math.max(8, rect.top - calHeight - 4)
      }
      setPos({ top, left: Math.max(8, left) })
    }
    setOpen(true)
  }

  function handleSelect(date: Date | undefined) {
    if (date) onChange(format(date, "yyyy-MM-dd"))
    setOpen(false)
  }

  // Close on outside click
  React.useEffect(() => {
    if (!open) return
    function handler(e: MouseEvent) {
      const target = e.target as Node
      if (triggerRef.current?.contains(target)) return
      const cal = document.getElementById("dp-calendar-portal")
      if (cal?.contains(target)) return
      setOpen(false)
    }
    document.addEventListener("mousedown", handler)
    return () => document.removeEventListener("mousedown", handler)
  }, [open])

  return (
    <>
      <Button
        ref={triggerRef}
        type="button"
        variant="outline"
        onClick={openCalendar}
        className={cn(
          "w-full justify-between text-left font-normal",
          !selectedDate && "text-muted-foreground",
          className
        )}
      >
        <span>{selectedDate ? format(selectedDate, "dd.MM.yyyy") : placeholder}</span>
        <CalendarIcon className="ml-2 h-4 w-4 opacity-50" />
      </Button>

      {open && typeof document !== "undefined" && createPortal(
        <div
          id="dp-calendar-portal"
          style={{ position: "fixed", top: pos.top, left: pos.left, zIndex: 9999 }}
          className="rounded-xl border border-border bg-popover shadow-xl"
        >
          <Calendar
            mode="single"
            selected={selectedDate}
            onSelect={handleSelect}
            initialFocus
          />
        </div>,
        document.body
      )}
    </>
  )
}

export { DatePicker }
