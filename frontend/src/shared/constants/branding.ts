/**
 * NeXusOmni brand tokens — the unified product identity for the frontend.
 * Used as fallback/defaults wherever the persisted instance settings have
 * not been customized yet (layout metadata, manifest, sidebar, favicon).
 *
 * Built on the OmniRoute MIT-licensed UI foundation; the brand itself is
 * original to this product.
 */
export const BRANDING = {
  name: "NeXusOmni",
  tagline: "Every AI model. One intelligence layer.",
  description:
    "NeXusOmni is your unified AI platform — smart chat over a provider-routing gateway with free-model guarantees, memory, and a dynamic model catalog.",
  metadata: {
    title: "NeXusOmni — AI Gateway for Multi-Provider LLMs",
    description:
      "NeXusOmni is an AI gateway for multi-provider LLMs. One endpoint for all your AI providers.",
  },
  colors: {
    primary: "#7c3aed", // violet-600
    primaryHover: "#6d28d9", // violet-700
    accent: "#06b6d4", // cyan-500
    accentHover: "#0891b2", // cyan-600
    accentLight: "#22d3ee", // cyan-400
    darkBg: "#0b0a12",
    lightBg: "#f9f9fb",
  },
  gradient: "linear-gradient(135deg, #7c3aed 0%, #22d3ee 100%)",
} as const;

export const APP_NAME = BRANDING.name;
export const APP_TAGLINE = BRANDING.tagline;
export const APP_DESCRIPTION = BRANDING.description;