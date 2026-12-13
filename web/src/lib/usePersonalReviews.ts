"use client";

import { useSyncExternalStore } from "react";
import { parseReviews, upsertReview, REVIEW_KEY, PERSONAL_EVENT, type PersonalReview } from "./personalReview";

let cachedRaw: string | null | undefined;
let cachedStore = parseReviews(null);
const serverStore = parseReviews(null);

function read() {
  let raw: string | null = null;
  try { raw = window.localStorage.getItem(REVIEW_KEY); } catch { /* A save surfaces storage failures. */ }
  if (raw !== cachedRaw) {
    cachedRaw = raw;
    cachedStore = parseReviews(raw);
  }
  return cachedStore;
}

function subscribe(callback: () => void) {
  window.addEventListener("storage", callback);
  window.addEventListener(PERSONAL_EVENT, callback);
  return () => {
    window.removeEventListener("storage", callback);
    window.removeEventListener(PERSONAL_EVENT, callback);
  };
}

export function usePersonalReviews() {
  const store = useSyncExternalStore(subscribe, read, () => serverStore);
  return {
    reviews: store.reviews,
    saveReview(review: Omit<PersonalReview, "savedAt">) {
      const saved = { ...review, ticker: review.ticker.toUpperCase(), savedAt: new Date().toISOString() };
      const next = upsertReview(read(), saved);
      window.localStorage.setItem(REVIEW_KEY, JSON.stringify(next));
      window.dispatchEvent(new Event(PERSONAL_EVENT));
      return saved;
    },
  };
}
