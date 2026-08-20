import type { MetadataRoute } from "next";
import { BRANDING } from "@/shared/constants/branding";

export default function manifest(): MetadataRoute.Manifest {
  return {
    name: `${BRANDING.name} AI Gateway`,
    short_name: BRANDING.name,
    description: BRANDING.description,
    start_url: "/dashboard",
    scope: "/",
    display: "standalone",
    orientation: "any",
    background_color: BRANDING.colors.darkBg,
    theme_color: BRANDING.colors.darkBg,
    categories: ["developer-tools", "productivity", "utilities"],
    lang: "en",
    dir: "ltr",
    prefer_related_applications: false,
    icons: [
      {
        src: "/icon-192.png",
        sizes: "192x192",
        type: "image/png",
        purpose: "any",
      },
      {
        src: "/icon-512.png",
        sizes: "512x512",
        type: "image/png",
        purpose: "any maskable",
      },
      {
        src: "/icon-512.png",
        sizes: "512x512",
        type: "image/png",
        purpose: "maskable",
      },
      {
        src: "/apple-touch-icon.png",
        sizes: "180x180",
        type: "image/png",
      },
    ],
    screenshots: [
      {
        src: "/screenshots/dashboard.png",
        sizes: "1280x720",
        type: "image/png",
        form_factor: "wide",
        label: `${BRANDING.name} Dashboard`,
      },
    ],
  };
}