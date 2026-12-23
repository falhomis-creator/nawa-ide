// Monaco, bundled locally: the editor core, the Monarch grammars and the JSON service. Workers are built by Vite
// (`?worker`), so nothing is fetched from a CDN. This module is only imported from lazy chunks.
import * as monaco from 'monaco-editor/esm/vs/editor/editor.api';
import 'monaco-editor/esm/vs/editor/edcore.main';
import 'monaco-editor/esm/vs/basic-languages/monaco.contribution';
import 'monaco-editor/esm/vs/language/json/monaco.contribution';
import EditorWorker from 'monaco-editor/esm/vs/editor/editor.worker?worker';
import JsonWorker from 'monaco-editor/esm/vs/language/json/json.worker?worker';
import { token, type Theme } from '../app/prefs';

(self as unknown as { MonacoEnvironment: monaco.Environment }).MonacoEnvironment = {
  getWorker: (_id: string, label: string) => (label === 'json' ? new JsonWorker() : new EditorWorker()),
};

const THEMES: Record<Theme, string> = { light: 'nawa-light', dark: 'nawa-dark' };

/** Monaco wants concrete colours, so the themes are rebuilt from the design tokens the browser resolved. */
export function applyTheme(theme: Theme): void {
  const c = (name: string) => token(name);
  const hex = (name: string) => c(name).replace('#', '');
  monaco.editor.defineTheme(THEMES[theme], {
    base: theme === 'dark' ? 'vs-dark' : 'vs',
    inherit: true,
    rules: [
      { token: 'comment', foreground: hex('--text-3'), fontStyle: 'italic' },
      { token: 'keyword', foreground: hex('--code') },
      { token: 'string', foreground: hex('--ok') },
      { token: 'number', foreground: hex('--info') },
      { token: 'type', foreground: hex('--info') },
      { token: 'tag', foreground: hex('--code') },
      { token: 'attribute.name', foreground: hex('--warn') },
      { token: 'delimiter', foreground: hex('--text-2') },
    ],
    colors: {
      'editor.background': c('--card'),
      'editor.foreground': c('--text'),
      'editorLineNumber.foreground': c('--text-3'),
      'editorLineNumber.activeForeground': c('--text'),
      'editor.lineHighlightBackground': c('--sunken'),
      'editor.lineHighlightBorder': c('--card'),
      'editor.selectionBackground': c('--sel'),
      'editor.inactiveSelectionBackground': c('--surface'),
      'editorCursor.foreground': c('--accent'),
      'editorIndentGuide.background1': c('--border'),
      'editorIndentGuide.activeBackground1': c('--border-2'),
      'editorWhitespace.foreground': c('--border-2'),
      'editorGutter.background': c('--card'),
      'editorWidget.background': c('--card'),
      'editorWidget.border': c('--border'),
      'editorSuggestWidget.background': c('--card'),
      'editorSuggestWidget.border': c('--border'),
      'editorSuggestWidget.selectedBackground': c('--surface'),
      'editorHoverWidget.background': c('--card'),
      'editorHoverWidget.border': c('--border'),
      'input.background': c('--field'),
      'input.border': c('--border'),
      'focusBorder': c('--accent'),
      'scrollbarSlider.background': c('--border'),
      'scrollbarSlider.hoverBackground': c('--border-2'),
      'scrollbarSlider.activeBackground': c('--border-2'),
      'minimap.background': c('--card'),
      'diffEditor.insertedTextBackground': c('--ok-line'),
      'diffEditor.removedTextBackground': c('--err-line'),
      'diffEditor.insertedLineBackground': c('--ok-bg'),
      'diffEditor.removedLineBackground': c('--err-bg'),
      'diffEditor.diagonalFill': c('--border'),
      'editorOverviewRuler.border': c('--card'),
    },
  });
  monaco.editor.setTheme(THEMES[theme]);
}

export const BASE_OPTIONS: monaco.editor.IEditorOptions = {
  automaticLayout: true,
  fontFamily: '"Cascadia Mono", Consolas, "DejaVu Sans Mono", monospace',
  fontSize: 13,
  lineHeight: 20,
  minimap: { enabled: false },
  scrollBeyondLastLine: false,
  renderLineHighlight: 'line',
  smoothScrolling: true,
  padding: { top: 8, bottom: 8 },
  unicodeHighlight: { ambiguousCharacters: false, invisibleCharacters: true }, // Arabic text in code is normal here
  stickyScroll: { enabled: false },
  fixedOverflowWidgets: true,
};

/** A stable URI per (root, path): the path keeps its extension, so Monaco picks the language from it. */
export function uriOf(root: string, path: string, variant = ''): monaco.Uri {
  let h = 5381;
  for (let i = 0; i < root.length; i++) h = ((h << 5) + h + root.charCodeAt(i)) >>> 0;
  return monaco.Uri.from({ scheme: 'nawa', authority: 'r' + h.toString(36), path: '/' + path, query: variant || undefined });
}

export { monaco };
