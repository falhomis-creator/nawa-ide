// Text lookup. Components never hold UI text: they ask for a dictionary key, and the language comes from the store.
import { useCallback } from 'react';
import { useStore } from '../app/store';
import type { Lang } from '../app/prefs';
import { ar, type Key } from './ar';
import { en } from './en';

export type { Key };
export type Vars = Record<string, string | number | null | undefined>;
export type T = (key: Key, vars?: Vars) => string;

const dictionaries: Record<Lang, Record<Key, string>> = { ar, en };

export function translate(lang: Lang, key: Key, vars?: Vars): string {
  const text = dictionaries[lang][key] ?? dictionaries.ar[key] ?? key;
  return vars ? text.replace(/\{(\w+)\}/g, (_m, name: string) => String(vars[name] ?? '')) : text;
}

export function useT(): T {
  const lang = useStore((s) => s.prefs.lang);
  return useCallback((key: Key, vars?: Vars) => translate(lang, key, vars), [lang]);
}
