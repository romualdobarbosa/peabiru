import { type Language, languageOf, otherLanguage } from "./language";

const TEXTS = {
  pt: { page: "pt-BR", title: "Como funciona, Peabiru", back: "Voltar pro mapa" },
  en: { page: "en", title: "How it works, Peabiru", back: "Back to the map (in Portuguese)" },
};

/** What the button says, in the language it leads to. */
const SWITCH_TO = { pt: "Ler em português", en: "Read in English" };

function byId(id: string): HTMLElement {
  const element = document.getElementById(id);
  if (!element) throw new Error(`#${id} is not in the page`);
  return element;
}

function show(language: Language): void {
  const other = otherLanguage(language);
  document.documentElement.lang = TEXTS[language].page;
  document.title = TEXTS[language].title;
  byId("back").textContent = TEXTS[language].back;
  byId(`text-${language}`).hidden = false;
  byId(`text-${other}`).hidden = true;
  const button = byId("language");
  button.textContent = SWITCH_TO[other];
  button.lang = TEXTS[other].page;
}

let current = languageOf(location.search);
show(current);

byId("language").addEventListener("click", () => {
  current = otherLanguage(current);
  // The address keeps the language, so it can be shared.
  history.replaceState(null, "", current === "en" ? "?lang=en" : location.pathname);
  show(current);
});
