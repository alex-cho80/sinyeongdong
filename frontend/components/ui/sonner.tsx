"use client";

import { Toaster as Sonner } from "sonner";

export function Toaster() {
  return (
    <Sonner
      position="top-right"
      toastOptions={{
        classNames: {
          toast: "border border-border bg-surface text-foreground shadow-md",
          description: "text-muted-foreground",
        },
      }}
    />
  );
}
