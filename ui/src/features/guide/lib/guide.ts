import type { Locale } from "@/shared/i18n/translate";

import en from "@/features/guide/content/en.json";
import gu from "@/features/guide/content/gu.json";
import hi from "@/features/guide/content/hi.json";

export type GuideSection = {
  id: string;
  title: string;
  body: string[];
  steps?: string[];
  tip?: string;
};

export type Guide = {
  title: string;
  intro: string;
  contents: string;
  stepsLabel: string;
  tipLabel: string;
  topLabel: string;
  sections: GuideSection[];
};

const GUIDES: Record<Locale, Guide> = { en, hi, gu };

export function getGuide(locale: Locale): Guide {
  return GUIDES[locale] ?? GUIDES.en;
}
