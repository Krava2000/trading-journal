"use client"

import * as React from "react"
import { DayPicker } from "react-day-picker"
import { ChevronLeft, ChevronRight } from "lucide-react"

import { cn } from "@/lib/utils"

export type CalendarProps = React.ComponentProps<typeof DayPicker>

function Calendar({ className, classNames, showOutsideDays = true, ...props }: CalendarProps) {
  return (
    <DayPicker
      showOutsideDays={showOutsideDays}
      className={cn("p-3 relative", className)}
      classNames={{
        // nav is a sibling to months (before it) in rdp v9 root
        nav: "absolute top-3 left-3 right-3 z-10 flex items-center justify-between h-9",
        button_previous: cn(
          "h-7 w-7 bg-transparent p-0 opacity-50 hover:opacity-100",
          "inline-flex items-center justify-center rounded-md border border-input",
          "hover:bg-accent hover:text-accent-foreground",
          "disabled:pointer-events-none disabled:opacity-30"
        ),
        button_next: cn(
          "h-7 w-7 bg-transparent p-0 opacity-50 hover:opacity-100",
          "inline-flex items-center justify-center rounded-md border border-input",
          "hover:bg-accent hover:text-accent-foreground",
          "disabled:pointer-events-none disabled:opacity-30"
        ),
        // months comes after nav in DOM — pointer-events-none so nav buttons are reachable
        months: "flex flex-col sm:flex-row gap-4 pointer-events-none",
        month: "flex flex-col gap-4 pointer-events-none",
        month_caption: "flex justify-center items-center h-9 pointer-events-none",
        caption_label: "text-sm font-medium",
        // restore pointer events for the actual grid
        month_grid: "w-full border-collapse space-y-1 pointer-events-auto",
        weekdays: "flex pointer-events-auto",
        weekday: "text-muted-foreground rounded-md w-8 font-normal text-[0.8rem] text-center",
        weeks: "w-full border-collapse pointer-events-auto",
        week: "flex w-full mt-2 pointer-events-auto",
        day: cn(
          "relative p-0 text-center text-sm pointer-events-auto",
          "focus-within:relative focus-within:z-20",
          "[&:has([aria-selected])]:bg-accent",
          "first:[&:has([aria-selected])]:rounded-l-md last:[&:has([aria-selected])]:rounded-r-md"
        ),
        day_button: cn(
          "h-8 w-8 p-0 font-normal pointer-events-auto",
          "inline-flex items-center justify-center rounded-full",
          "hover:bg-accent hover:text-accent-foreground",
          "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
          "aria-selected:opacity-100"
        ),
        selected:
          "[&>button]:bg-primary [&>button]:text-primary-foreground [&>button]:hover:bg-primary [&>button]:hover:text-primary-foreground",
        today: "[&>button]:bg-accent [&>button]:text-accent-foreground",
        outside: "text-muted-foreground opacity-50 aria-selected:bg-accent/50 aria-selected:text-muted-foreground aria-selected:opacity-30",
        disabled: "text-muted-foreground opacity-50",
        range_middle: "aria-selected:bg-accent aria-selected:text-accent-foreground",
        hidden: "invisible",
        ...classNames,
      }}
      components={{
        Chevron: ({ orientation }) =>
          orientation === "left"
            ? <ChevronLeft className="h-4 w-4" />
            : <ChevronRight className="h-4 w-4" />,
      }}
      {...props}
    />
  )
}

Calendar.displayName = "Calendar"

export { Calendar }
