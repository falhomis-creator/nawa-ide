// Theme, direction and language. `nawa.theme` and `nawa.dir` are the keys the chat shell already uses, so a choice
// made in one shell is the choice in the other; `nawa.lang` is new with the IDE shell.

export type Theme = 'light' | 'dark';
export type Dir = 'rtl' | 'ltr';
export type Lang = 'ar' | 'en';
export interface Prefs { theme: Theme; dir: Dir; lang: Lang }

const read = (key: string): string | null => {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null; // private mode
  }
};

export const remember = (key: string, value: string): void => {
  try {
    window.localStorage.setItem(key, value);
  } catch {
    /* private mode: the choice lasts for this page only */
  }
};

export const recall = read;

export function initialPrefs(): Prefs {
  const lang: Lang = read('nawa.lang') === 'en' ? 'en' : 'ar';
  const stored = read('nawa.dir');
  const dir: Dir = stored === 'ltr' || stored === 'rtl' ? stored : lang === 'en' ? 'ltr' : 'rtl';
  return { theme: read('nawa.theme') === 'dark' ? 'dark' : 'light', dir, lang };
}

export function applyPrefs(p: Prefs): void {
  const d = document.documentElement;
  d.dataset.theme = p.theme;
  d.dir = p.dir;
  d.lang = p.lang;
}

export function savePrefs(p: Prefs): void {
  remember('nawa.theme', p.theme);
  remember('nawa.dir', p.dir);
  remember('nawa.lang', p.lang);
}

/** Switching language flips the layout with it: Arabic is right-to-left, English left-to-right. */
export const withLang = (p: Prefs, lang: Lang): Prefs => ({ ...p, lang, dir: lang === 'en' ? 'ltr' : 'rtl' });

/** A design token as the browser resolved it for the current theme (Monaco and xterm need concrete values). */
export const token = (name: string): string => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
