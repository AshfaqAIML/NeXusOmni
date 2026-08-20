/**
 * Shared NeXus AI client preferences — persisted in localStorage and consumed
 * by both the AI Preferences page (editing) and the Unified Chat page
 * (hydration of defaults at mount).
 */

export const NEXUS_PREFS_KEY = "nexus-ai-prefs";

export type NexusPrefs = {
  policy: string;
  freeOnly: boolean;
  rtk: boolean;
  memoryOn: boolean;
  knowledgeOn: boolean;
  preferredModel: string;
};

export const DEFAULT_PREFS: NexusPrefs = {
  policy: "balanced",
  freeOnly: false,
  rtk: true,
  memoryOn: false,
  knowledgeOn: false,
  preferredModel: "auto",
};

export function loadPrefs(): NexusPrefs {
  try {
    const raw = localStorage.getItem(NEXUS_PREFS_KEY);
    if (!raw) return DEFAULT_PREFS;
    const parsed = JSON.parse(raw) as Partial<NexusPrefs>;
    return { ...DEFAULT_PREFS, ...parsed };
  } catch {
    return DEFAULT_PREFS;
  }
}