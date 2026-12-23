export type Language = "pt" | "en";

/** The language that the address asks for, as in "?lang=en". Portuguese without one. */
export function languageOf(search: string): Language {
  return new URLSearchParams(search).get("lang") === "en" ? "en" : "pt";
}

export function otherLanguage(language: Language): Language {
  return language === "pt" ? "en" : "pt";
}
