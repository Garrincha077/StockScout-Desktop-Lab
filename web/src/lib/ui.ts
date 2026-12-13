import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

/** The single class-merge utility used across the UI. */
export function cn(...inputs: ClassValue[]): string {
  return twMerge(clsx(inputs));
}
